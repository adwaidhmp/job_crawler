import pytest

from app.core.security import create_token
from app.models import User
from tests.conftest import sign_up

PROFILE = {"name": " Sam ", "contact_email": "sam@example.com", "phone": "+91 98765 43210", "city": "Kochi", "linkedin_url": "linkedin.com/in/sam", "github_url": "", "portfolio_url": None,
           "role": "Python  Developer", "experience": "0-1", "skills": ["python", "fast api", "Python"], "locations": ["Kerala", "kerala"], "work_modes": ["remote"], "employment_types": []}


async def test_profile_is_empty_then_saved_and_replaced(api):
    empty = (await api.get("/auth/me/profile")).json()
    assert empty["role"] == "" and empty["skills"] == [] and empty["experience"] is None
    saved = await api.put("/auth/me/profile", json=PROFILE)
    assert saved.status_code == 200, saved.text
    assert (await api.get("/auth/me/profile")).json() == saved.json() == {
        **PROFILE, "name": "Sam", "linkedin_url": "https://linkedin.com/in/sam", "github_url": None, "role": "Python Developer", "skills": ["Python", "FastAPI"], "locations": ["kerala"]}
    assert (await api.get("/auth/me")).json()["name"] == "Sam"
    await api.put("/auth/me/profile", json={"name": "Sam"})
    assert (await api.get("/auth/me/profile")).json()["skills"] == []


async def test_profile_belongs_to_one_user(api, anon):
    await api.put("/auth/me/profile", json=PROFILE)
    other = await sign_up(anon, "other@example.com")
    assert (await anon.get("/auth/me/profile", headers=other)).json()["role"] == ""


@pytest.mark.parametrize(("field", "value"), [
    ("contact_email", "nope"), ("phone", "call me"), ("phone", "+ ( ) - -"), ("linkedin_url", "javascript://x.y/%0aalert(1)"), ("github_url", "https://user@github.com/x"),
    ("portfolio_url", "https://a b.com"), ("role", "123"), ("experience", "forever")])
async def test_wrong_profile_values_name_the_field(api, field, value):
    response = await api.put("/auth/me/profile", json={field: value})
    assert response.status_code == 422 and response.json()["errors"][0]["field"] == field


async def test_changing_the_password_ends_other_sessions(anon):
    old = await sign_up(anon, "me@example.com")
    wrong = await anon.post("/auth/me/password", json={"current_password": "not-it", "new_password": "another-long-password"}, headers=old)
    assert wrong.status_code == 400 and wrong.json()["detail"] == "Your current password is incorrect."  # 401 would sign the browser out
    assert (await anon.post("/auth/me/password", json={"current_password": "long-enough-password", "new_password": "short"}, headers=old)).status_code == 422
    assert (await anon.get("/auth/me", headers=old)).status_code == 200
    changed = await anon.post("/auth/me/password", json={"current_password": "long-enough-password", "new_password": "another-long-password"}, headers=old)
    assert changed.status_code == 200 and "httponly" in changed.headers["set-cookie"].lower()
    assert (await anon.get("/auth/me")).status_code == 200  # this browser has the new cookie
    anon.cookies.clear()
    assert (await anon.get("/auth/me", headers=old)).status_code == 401
    assert (await anon.get("/search/1/progress", headers=old)).status_code == 401
    assert (await anon.post("/auth/login", json={"email": "me@example.com", "password": "long-enough-password"})).status_code == 401
    assert (await anon.post("/auth/login", json={"email": "me@example.com", "password": "another-long-password"})).status_code == 200


async def test_a_token_for_another_password_is_refused(anon, db):
    await sign_up(anon, "me@example.com")
    assert (await db.get(User, 1)) is not None
    assert (await anon.get("/auth/me", headers={"Authorization": f"Bearer {create_token(1, 'other-hash')}"})).status_code == 401
