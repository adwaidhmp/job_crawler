import json

import pytest

from app.api import auth
from app.core.config import Settings
from app.create_user import create_user
from app.services.discovery.engine import run_session
from tests.conftest import sign_up
from tests.factories import LONG, criteria
from tests.fakes import source, use_sources

CRITERIA = criteria().model_dump()


@pytest.fixture
async def searched(api, queued, monkeypatch, settings):
    """A finished search with four jobs. Returns (client, search id)."""
    use_sources(monkeypatch, source("good", [
        {"company": "Alpha", "salary_min": 1000000, "salary_max": 1500000, "currency": "INR", "period": "year", "employment": "Full-time"},
        {"company": "Beta", "title": "Python Developer", "location": "Remote, India", "description_html": LONG.replace("1-2 years", "4+ years")},
        {"company": "Gamma", "title": "Data Engineer"}]), source("down", [], fail="down.example could not be reached"))
    response = await api.post("/search/start", json={"criteria": CRITERIA})
    assert response.status_code == 202, response.text
    await run_session(queued[0], settings)
    return api, queued[0]


async def test_register_login_and_me(anon):
    body = {"email": "New@Example.com", "password": "long-enough-password", "name": "New"}
    created = await anon.post("/auth/register", json=body)
    assert created.status_code == 201 and created.json()["user"]["email"] == "new@example.com"
    cookie = created.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert (await anon.get("/auth/me")).json()["name"] == "New"  # signed in through the cookie
    assert (await anon.post("/auth/register", json=body)).status_code == 409
    assert (await anon.post("/auth/logout")).status_code == 204
    assert (await anon.get("/auth/me")).status_code == 401
    assert (await anon.post("/auth/login", json={"email": "new@example.com", "password": "wrong"})).status_code == 401
    assert (await anon.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong"})).json()["detail"] == "The username or password is incorrect."
    assert (await anon.post("/auth/login", json={"email": "NEW@example.com", "password": body["password"]})).status_code == 200


async def test_account_created_on_the_server_can_sign_in_while_registration_is_closed(anon, monkeypatch):
    assert (await anon.get("/auth/options")).json() == {"registration_open": True}
    monkeypatch.setattr(auth, "get_settings", lambda: Settings(allow_registration=False))
    assert (await anon.get("/auth/options")).json() == {"registration_open": False}
    assert (await anon.post("/auth/register", json={"email": "a@example.com", "password": "long-enough-password"})).status_code == 403
    await create_user("Sam", "short")
    assert (await anon.post("/auth/login", json={"email": "sam", "password": "wrong"})).status_code == 401
    signed_in = await anon.post("/auth/login", json={"email": " SAM ", "password": "short"})
    assert signed_in.status_code == 200 and signed_in.json()["user"]["email"] == "sam"


async def test_skill_list(api):
    groups = {g["name"]: [s["name"] for s in g["skills"]] for g in (await api.get("/skills")).json()}
    assert {"Python", "Java"} <= set(groups["Programming languages"]) and "Machine Learning" in groups["AI and machine learning"]


async def test_validation_errors_name_the_field_and_hide_the_password(anon):
    response = await anon.post("/auth/register", json={"email": "a@example.com", "password": "shorty"})
    assert response.status_code == 422 and response.json()["errors"][0]["field"] == "password"
    assert "shorty" not in response.text


async def test_everything_needs_a_sign_in(anon):
    for path in ("/jobs", "/jobs/1", "/profiles", "/applications", "/notifications", "/sources", "/search", "/search/1", "/search/1/progress", "/config"):
        assert (await anon.get(path)).status_code == 401, path
    assert (await anon.get("/jobs", headers={"Authorization": "Bearer nonsense"})).status_code == 401
    assert (await anon.get("/health")).json() == {"status": "ok", "database": True, "redis": True}


async def test_login_attempts_are_limited(anon, monkeypatch):
    from app.core import ratelimit
    monkeypatch.setattr(ratelimit, "get_settings", lambda: Settings(trusted_proxy_count=0))
    from app.api import deps
    monkeypatch.setattr(deps, "get_settings", lambda: Settings(rate_limit_auth_per_minute=3))
    codes = [(await anon.post("/auth/login", json={"email": "a@example.com", "password": "x"}, headers={"X-Forwarded-For": f"1.1.1.{i}"})).status_code for i in range(5)]
    assert codes.count(429) >= 1 and codes[0] == 401  # a forged X-Forwarded-For does not help


async def test_start_validates_and_does_not_start_twice(api, queued):
    assert (await api.post("/search/start", json={})).status_code == 422
    for bad in ({"role": "?"}, {"experience": "lots"}, {"role": ""}, {"salary_currency": "XYZ"}, {"skills": ["x"] * 41}):
        assert (await api.post("/search/start", json={"criteria": CRITERIA | bad})).status_code == 422, bad
    first = await api.post("/search/start", json={"criteria": CRITERIA})
    second = await api.post("/search/start", json={"criteria": CRITERIA})
    assert first.json()["id"] == second.json()["id"] and len(queued) == 1
    assert first.json()["status"] == "queued" and first.json()["jobs_found"] == 0


async def test_queue_outage_is_reported(api, monkeypatch):
    from app.api import search

    async def broken(_):
        raise ConnectionError

    monkeypatch.setattr(search, "enqueue", broken)
    assert (await api.post("/search/start", json={"criteria": CRITERIA})).status_code == 503
    assert (await api.get("/search")).json()[0]["status"] == "failed"


async def test_search_summary_and_progress_stream(searched):
    api, search_id = searched
    summary = (await api.get(f"/search/{search_id}")).json()
    assert summary["status"] == "partial" and summary["sources_succeeded"] == 1 and summary["sources_failed"] == 1
    assert summary["jobs_found"] == 3 and summary["finished_at"]
    stream = (await api.get(f"/search/{search_id}/progress")).text
    data = next(line[6:] for line in stream.splitlines() if line.startswith("data: {\"id"))
    assert json.loads(data) == summary and "event: done" in stream


async def test_results_filters_sorting_and_paging(searched):
    api, search_id = searched

    async def companies(**params):
        response = await api.get(f"/search/{search_id}/results", params=params)
        assert response.status_code == 200, response.text
        return [j["company"] for j in response.json()["items"]]

    page = (await api.get(f"/search/{search_id}/results")).json()
    top = page["items"][0]
    assert page["total"] == 3 and page["companies"] == ["Alpha", "Beta", "Gamma"]
    assert top["company"] == "Alpha" and top["is_new"] and top["match"]["band"] in ("strong", "excellent") and top["sources"][0]["source_name"] == "Good"
    assert await companies(sort="company") == ["Alpha", "Beta", "Gamma"]
    assert (await companies(sort="salary"))[0] == "Alpha"
    assert await companies(min_score=top["match"]["score"]) == ["Alpha"]
    assert await companies(max_experience=2, sort="company") == ["Alpha", "Gamma"]
    assert await companies(work_mode="remote") == ["Beta"]
    assert await companies(work_mode="unknown", sort="company") == ["Alpha", "Gamma"]
    assert await companies(location="pune", sort="company") == ["Alpha", "Gamma"]
    assert await companies(company="bet") == ["Beta"]
    assert await companies(company="100%") == []
    assert await companies(source="down") == []
    assert await companies(employment_type="full_time") == ["Alpha"]
    assert await companies(min_salary_usd=10000) == ["Alpha"]
    assert await companies(q="data eng") == ["Gamma"]
    first = (await api.get(f"/search/{search_id}/results", params={"limit": 2, "sort": "company"})).json()
    assert [j["company"] for j in first["items"]] == ["Alpha", "Beta"]
    assert await companies(limit=2, sort="company", cursor=first["next_cursor"]) == ["Gamma"]
    assert (await api.get(f"/search/{search_id}/results", params={"sort": "nonsense"})).status_code == 422


async def test_job_details_and_match(searched):
    api, _ = searched
    job_id = (await api.get("/jobs")).json()["items"][0]["id"]
    job = (await api.get(f"/jobs/{job_id}")).json()
    assert "PostgreSQL" in job["required_skills"] and job["preferred_skills"] == ["Kubernetes"] and "<" not in job["description"]
    assert job["match"] == (await api.get(f"/jobs/{job_id}/match")).json()
    assert {b["key"]: b["weight"] for b in job["match"]["breakdown"]} == {"skills": 35, "experience": 25, "role": 20, "location": 10, "employment": 5, "other": 5}
    assert (await api.get("/jobs/99999")).status_code == 404


async def test_saving_and_tracking(searched):
    api, _ = searched
    jobs = {j["company"]: j["id"] for j in (await api.get("/jobs")).json()["items"]}
    for _ in range(2):
        assert (await api.post(f"/jobs/{jobs['Alpha']}/save")).status_code == 204
    assert [j["company"] for j in (await api.get("/jobs", params={"saved_only": True})).json()["items"]] == ["Alpha"]
    await api.delete(f"/jobs/{jobs['Alpha']}/save")
    assert (await api.get("/jobs", params={"saved_only": True})).json()["total"] == 0
    created = await api.post("/applications", json={"job_id": jobs["Alpha"], "status": "applied", "applied_on": "2026-12-01"})
    assert created.status_code == 201 and (await api.post("/applications", json={"job_id": jobs["Alpha"]})).status_code == 409
    path = f"/applications/{created.json()['id']}"
    updated = (await api.patch(path, json={"status": "interview", "notes": "Call Asha", "interview_at": "2027-01-05T10:00:00Z", "applied_on": None})).json()
    assert updated["status"] == "interview" and updated["notes"] == "Call Asha" and updated["applied_on"] is None and updated["job"]["company"] == "Alpha"
    assert (await api.patch(path, json={"status": "hired"})).status_code == 422
    await api.post("/applications", json={"job_id": jobs["Beta"], "status": "not_interested"})
    assert (await api.get("/applications", params={"status": "interview"})).json()["total"] == 1
    assert "Beta" not in [j["company"] for j in (await api.get("/jobs")).json()["items"]]
    assert "Beta" in [j["company"] for j in (await api.get("/jobs", params={"include_dismissed": True})).json()["items"]]
    assert (await api.delete(path)).status_code == 204


async def test_users_cannot_see_each_other(searched):
    api, search_id = searched
    job_id = (await api.get("/jobs")).json()["items"][0]["id"]
    application = (await api.post("/applications", json={"job_id": job_id})).json()["id"]
    profile = (await api.post("/profiles", json=CRITERIA | {"name": "Mine"})).json()["id"]
    other = await sign_up(api, "other@example.com")
    for method, path in (("GET", f"/search/{search_id}"), ("GET", f"/search/{search_id}/results"), ("GET", f"/search/{search_id}/progress"), ("GET", f"/jobs/{job_id}/match"),
                         ("PATCH", f"/applications/{application}"), ("DELETE", f"/applications/{application}"), ("PATCH", f"/profiles/{profile}"), ("DELETE", f"/profiles/{profile}"),
                         ("PATCH", f"/monitoring/{profile}"), ("DELETE", f"/monitoring/{profile}"), ("POST", "/notifications/1/read")):
        response = await api.request(method, path, headers=other, json={} if method == "PATCH" else None)
        assert response.status_code == 404, (method, path, response.status_code)
    assert (await api.post("/search/start", headers=other, json={"profile_id": profile})).status_code == 404
    assert (await api.get("/jobs", headers=other)).json()["total"] == 0


async def test_profiles_and_monitoring(searched):
    api, search_id = searched
    profile = (await api.post("/profiles", json=CRITERIA | {"name": "Backend in India"})).json()
    assert profile["last_search_id"] == search_id  # the one-off search became this profile
    path = f"/profiles/{profile['id']}"
    before = (await api.get("/jobs")).json()["items"][0]["match"]["score"]
    patched = await api.patch(path, json={"skills": ["Rust"], "name": "Renamed"})
    assert patched.json()["name"] == "Renamed" and patched.json()["criteria"]["skills"] == ["Rust"] and patched.json()["criteria"]["role"] == CRITERIA["role"]
    assert (await api.get("/jobs")).json()["items"][0]["match"]["score"] < before  # existing results are scored again
    assert (await api.patch(path, json={"experience": "lots"})).status_code == 422
    assert (await api.patch(path, json={"user_id": 2})).status_code == 422
    assert (await api.post("/monitoring/enable", json={"profile_id": profile["id"], "interval_hours": 5})).status_code == 422
    assert (await api.post("/monitoring/enable", json={"profile_id": profile["id"], "interval_hours": 12})).json()["enabled"]
    assert (await api.patch(f"/monitoring/{profile['id']}", json={"enabled": False, "interval_hours": 24})).json()["interval_hours"] == 24
    assert (await api.get("/profiles")).json()[0]["schedule"]["enabled"] is False
    assert (await api.delete(f"/monitoring/{profile['id']}")).status_code == 204
    assert (await api.delete(path)).status_code == 204 and (await api.get("/profiles")).json() == []


async def test_sources_config_and_preferences(searched):
    api, _ = searched
    sources = {s["key"]: s for s in (await api.get("/sources")).json()}
    assert sources["down"]["consecutive_failures"] == 1 and sources["down"]["last_error"] and sources["good"]["last_success_at"]
    config = (await api.get("/config")).json()
    assert config["ai_enabled"] is False and "key" not in json.dumps(config)
    preferences = (await api.patch("/auth/me/notifications", json={"new_match": True})).json()["notification_preferences"]
    assert preferences["new_match"] and preferences["high_match"]
    assert (await api.get("/notifications")).json()["unread"] == 0
    assert (await api.post("/notifications/read-all")).status_code == 204


def test_production_refuses_a_weak_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(environment="production", jwt_secret="short")
