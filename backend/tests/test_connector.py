"""The MCP connector, used over HTTP the way Claude uses it."""
import asyncio
import base64
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import func, select, update

from app.connector import provider
from app.connector.tools import TOOLS
from app.core.config import Settings
from app.core.db import session_scope
from app.main import create_app
from app.models import OAuthClient, OAuthGrant, OAuthToken, User
from app.services.discovery.engine import run_session
from tests.conftest import sign_up
from tests.factories import criteria
from tests.fakes import source, use_sources

BASE = "https://jobs.example.com"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
PASSWORD = "long-enough-password"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
CRITERIA = criteria().model_dump()


@asynccontextmanager
async def running(app):
    """Start and stop the app in one task. Pytest uses two for a fixture, which the MCP session manager does not allow."""
    ready, stop = asyncio.Event(), asyncio.Event()

    async def run():
        async with app.router.lifespan_context(app):
            ready.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await ready.wait()
    try:
        yield
    finally:
        stop.set()
        await task


@pytest.fixture
async def web(infra, queued):
    app = create_app()  # the MCP session manager runs once per app
    async with running(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as client:
        yield client


async def register(web, redirect=CALLBACK, **extra) -> httpx.Response:
    return await web.post("/register", json={"client_name": "Claude", "redirect_uris": [redirect], "token_endpoint_auth_method": "none", **extra})


async def authorize(web, client_id, redirect=CALLBACK, **extra) -> httpx.Response:
    return await web.get("/authorize", params={"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "code_challenge": CHALLENGE, "code_challenge_method": "S256",
                                               "state": "st&te", "scope": "jobhunter", "resource": f"{BASE}/mcp", **extra})


async def approve(web, consent_url, email="me@example.com", decision="allow") -> dict:
    """Sign in on the page, decide, and return what the app receives."""
    key = urlsplit(consent_url).query
    signed_in = await web.post(f"/api/oauth/login?{key}", data={"email": email, "password": PASSWORD})
    assert signed_in.status_code == 303 and signed_in.headers["location"] == f"/api/oauth/consent?{key}", signed_in.text
    page = await web.get(signed_in.headers["location"])
    assert "Allow Claude to use your account?" in page.text and email in page.text and "claude.ai" in page.text
    done = await web.post(f"/api/oauth/decision?{key}", data={"decision": decision})
    assert done.status_code == 303
    web.cookies.clear()
    return {k: v[0] for k, v in parse_qs(urlsplit(done.headers["location"]).query).items()} | {"_to": done.headers["location"].partition("?")[0]}


async def exchange(web, client_id, code, **extra) -> httpx.Response:
    return await web.post("/token", data={"grant_type": "authorization_code", "client_id": client_id, "code": code, "redirect_uri": CALLBACK, "code_verifier": VERIFIER,
                                          "resource": f"{BASE}/mcp", **extra})


async def refresh(web, client_id, token) -> httpx.Response:
    return await web.post("/token", data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": token})


async def connect(web, email="me@example.com") -> tuple[str, dict]:
    client_id = (await register(web)).json()["client_id"]
    answer = await approve(web, (await authorize(web, client_id)).headers["location"], email)
    response = await exchange(web, client_id, answer["code"])
    assert response.status_code == 200, response.text
    return client_id, response.json()


async def rpc(web, token, method, params=None) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
    return await web.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def caller(web, token):
    async def call(tool, /, _error=False, **arguments):
        response = await rpc(web, token, "tools/call", {"name": tool, "arguments": arguments})
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        text = result["content"][0]["text"]
        assert bool(result.get("isError")) == _error, text
        return text if _error or text[0] not in "[{" else json.loads(text)
    return call


@pytest.fixture
async def me(web):
    """The REST headers of a signed-up user."""
    headers = await sign_up(httpx.AsyncClient(transport=web._transport, base_url=f"{BASE}/api"), "me@example.com")
    return headers


# --- OAuth ---

async def test_claude_can_discover_the_sign_in(web):
    refused = await web.post("/mcp", json={})
    assert refused.status_code == 401
    assert f'resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp"' in refused.headers["www-authenticate"]
    resource = (await web.get("/.well-known/oauth-protected-resource/mcp")).json()
    assert resource["resource"] == f"{BASE}/mcp" and resource["authorization_servers"] == [BASE]
    server = (await web.get("/.well-known/oauth-authorization-server")).json()
    assert server["issuer"] == BASE and server["registration_endpoint"] == f"{BASE}/register"
    assert server["code_challenge_methods_supported"] == ["S256"] and "none" in server["token_endpoint_auth_methods_supported"]


async def test_connect_and_use(web, me):
    _, tokens = await connect(web)
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    started = await rpc(web, tokens["access_token"], "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "Claude", "version": "1"}})
    assert started.json()["result"]["serverInfo"]["name"] == "JobHunter AI" and "never applies" in started.json()["result"]["instructions"]
    assert (await caller(web, tokens["access_token"])("get_account"))["user"]["email"] == "me@example.com"
    async with session_scope() as db:  # only hashes are stored
        assert not {tokens["access_token"], tokens["refresh_token"]} & set((await db.execute(select(OAuthToken.token_hash))).scalars())


async def test_answer_returns_to_the_app_with_its_state(web, me):
    client_id = (await register(web)).json()["client_id"]
    url = (await authorize(web, client_id)).headers["location"]
    allowed = await approve(web, url)
    assert allowed["_to"] == CALLBACK and allowed["state"] == "st&te" and allowed["code"]
    assert (await web.get(url)).status_code == 410  # a request is answered once
    denied = await approve(web, (await authorize(web, client_id)).headers["location"], decision="deny")
    assert denied["error"] == "access_denied" and denied["state"] == "st&te" and "code" not in denied


async def test_nothing_is_allowed_without_signing_in(web, me):
    client_id = (await register(web)).json()["client_id"]
    url = (await authorize(web, client_id)).headers["location"]
    page = await web.get(url)
    assert "Sign in to continue" in page.text and page.headers["x-frame-options"] == "DENY" and "no-store" in page.headers["cache-control"]
    key = urlsplit(url).query
    back = await web.post(f"/api/oauth/decision?{key}", data={"decision": "allow"})
    assert back.status_code == 303 and back.headers["location"].startswith("/api/oauth/consent")
    wrong = await web.post(f"/api/oauth/login?{key}", data={"email": '"><script>', "password": "wrong"})
    assert wrong.status_code == 401 and "password is incorrect" in wrong.text and "<script>" not in wrong.text


async def test_the_app_name_is_escaped(web):
    client_id = (await register(web, client_name="<img src=x onerror=alert(1)>")).json()["client_id"]
    page = await web.get((await authorize(web, client_id)).headers["location"])
    assert "<img" not in page.text and "&lt;img" in page.text


@pytest.mark.parametrize("redirect", ["https://evil.example/cb", "http://claude.ai/cb", "https://claude.ai.evil.example/cb", "https://claude.ai:8443/cb", "https://claude.ai@evil.example/cb", "javascript:alert(1)"])
async def test_codes_are_only_sent_to_known_hosts(web, redirect):
    response = await register(web, redirect)
    assert response.status_code == 400 and response.json()["error"] in ("invalid_redirect_uri", "invalid_client_metadata")


async def test_redirect_must_be_the_registered_one(web):
    client_id = (await register(web)).json()["client_id"]
    assert (await authorize(web, client_id, "https://claude.ai/other")).status_code == 400
    local = (await register(web, "http://localhost:3118/callback")).json()["client_id"]  # Claude Code: the port changes each time
    assert (await authorize(web, local, "http://localhost:50999/callback")).status_code == 302
    assert (await authorize(web, local, "http://localhost:50999/other")).status_code == 400


async def test_codes_need_the_verifier_and_work_once(web, me):
    client_id = (await register(web)).json()["client_id"]
    code = (await approve(web, (await authorize(web, client_id)).headers["location"]))["code"]
    assert (await exchange(web, client_id, code, code_verifier="x" * 64)).json()["error"] == "invalid_grant"
    other = (await register(web)).json()["client_id"]
    assert (await exchange(web, other, code)).json()["error"] == "invalid_grant"
    assert (await exchange(web, client_id, code)).status_code == 200
    assert (await exchange(web, client_id, code)).json()["error"] == "invalid_grant"


async def test_another_resource_is_refused(web):
    client_id = (await register(web)).json()["client_id"]
    answer = await authorize(web, client_id, resource="https://other.example/mcp")
    assert "error=invalid_target" in answer.headers["location"]


async def test_a_client_with_a_secret_must_send_it(web, me):
    created = (await register(web, token_endpoint_auth_method="client_secret_post")).json()
    code = (await approve(web, (await authorize(web, created["client_id"])).headers["location"]))["code"]
    assert (await exchange(web, created["client_id"], code)).status_code == 401
    assert (await exchange(web, created["client_id"], code, client_secret="wrong")).status_code == 401
    assert (await exchange(web, created["client_id"], code, client_secret=created["client_secret"])).status_code == 200
    async with session_scope() as db:
        assert created["client_secret"] not in json.dumps((await db.get(OAuthClient, created["client_id"])).info)


async def test_refresh_rotates_and_a_stolen_token_ends_the_connection(web, me):
    client_id, first = await connect(web)
    second = (await refresh(web, client_id, first["refresh_token"])).json()
    assert second["refresh_token"] != first["refresh_token"]
    retry = await refresh(web, client_id, first["refresh_token"])  # the answer got lost and the client repeats the request
    assert retry.status_code == 200
    for token in (second, retry.json()):
        assert (await rpc(web, token["access_token"], "tools/list")).status_code == 200
    async with session_scope() as db:
        await db.execute(update(OAuthToken).where(OAuthToken.used_at.is_not(None)).values(used_at=datetime.now(UTC) - timedelta(minutes=5)))
    assert (await refresh(web, client_id, first["refresh_token"])).json()["error"] == "invalid_grant"
    assert (await rpc(web, second["access_token"], "tools/list")).status_code == 401
    assert (await refresh(web, client_id, second["refresh_token"])).json()["error"] == "invalid_grant"


async def test_expired_tokens_and_blocked_users_are_refused(web, me):
    client_id, tokens = await connect(web)
    async with session_scope() as db:
        await db.execute(update(User).values(is_active=False))
    assert (await rpc(web, tokens["access_token"], "tools/list")).status_code == 401
    assert (await refresh(web, client_id, tokens["refresh_token"])).json()["error"] == "invalid_grant"
    async with session_scope() as db:
        await db.execute(update(User).values(is_active=True))
        await db.execute(update(OAuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert (await rpc(web, tokens["access_token"], "tools/list")).status_code == 401
    assert (await refresh(web, client_id, tokens["refresh_token"])).json()["error"] == "invalid_grant"
    await connect(web)  # connecting again clears out what expired
    async with session_scope() as db:
        assert (await db.execute(select(func.count()).select_from(OAuthGrant))).scalar_one() == 1


async def test_tokens_do_not_work_across_the_two_apis(web, me):
    _, tokens = await connect(web)
    assert (await web.get("/api/jobs", headers={"Authorization": f"Bearer {tokens['access_token']}"})).status_code == 401
    assert (await rpc(web, me["Authorization"][7:], "tools/list")).status_code == 401


async def test_connected_apps_can_be_disconnected(web, me):
    client_id, tokens = await connect(web)
    other = await sign_up(httpx.AsyncClient(transport=web._transport, base_url=f"{BASE}/api"), "other@example.com")
    listed = (await web.get("/api/oauth/connections", headers=me)).json()
    assert listed["url"] == f"{BASE}/mcp" and [c["name"] for c in listed["connections"]] == ["Claude"]
    path = f"/api/oauth/connections/{listed['connections'][0]['id']}"
    assert (await web.get("/api/oauth/connections", headers=other)).json()["connections"] == []
    assert (await web.delete(path, headers=other)).status_code == 404 and (await web.delete(path)).status_code == 401
    assert (await web.delete(path, headers=me)).status_code == 204
    assert (await rpc(web, tokens["access_token"], "tools/list")).status_code == 401
    assert (await refresh(web, client_id, tokens["refresh_token"])).json()["error"] == "invalid_grant"
    client_id, tokens = await connect(web)
    assert (await web.post("/revoke", data={"client_id": client_id, "token": tokens["refresh_token"]})).status_code == 200
    assert (await rpc(web, tokens["access_token"], "tools/list")).status_code == 401


async def test_registrations_are_limited(web, monkeypatch):
    monkeypatch.setattr(provider, "REGISTRATIONS_PER_HOUR", 2)
    assert [(await register(web)).status_code for _ in range(3)] == [201, 201, 429]


async def test_connector_is_off_without_a_public_url(infra, monkeypatch):
    monkeypatch.setattr("app.main.get_settings", lambda: Settings(public_url=None))
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as client:
        for path in ("/mcp", "/register", "/token", "/.well-known/oauth-authorization-server"):
            assert (await client.post(path)).status_code == 404


@pytest.mark.parametrize("url", ["http://jobs.example.com", "jobs.example.com", "https://jobs.example.com/app", "https://a@jobs.example.com", "ftp://x"])
def test_public_url_is_checked(url):
    with pytest.raises(ValueError, match="PUBLIC_URL"):
        Settings(public_url=url)


def test_public_url_is_tidied():
    assert Settings(public_url=" https://Jobs.example.com/ ").public_url == BASE and Settings(public_url="").public_url is None


# --- Tools ---

# Every feature of the web app, and the tool that offers it. A new endpoint must be added here.
FEATURES = {
    "POST /api/search/start": "start_search", "POST /api/search/page": "crawl_careers_page", "GET /api/search": "list_searches", "GET /api/search/{search_id}": "get_search",
    "GET /api/search/{search_id}/progress": "get_search", "GET /api/search/{search_id}/results": "list_jobs", "GET /api/jobs": "list_jobs", "GET /api/jobs/{job_id}": "get_job",
    "GET /api/jobs/{job_id}/match": "get_job", "POST /api/jobs/{job_id}/contacts": "find_hr_contacts", "POST /api/jobs/{job_id}/save": "save_job", "DELETE /api/jobs/{job_id}/save": "unsave_job",
    "POST /api/applications": "track_application", "GET /api/applications": "list_applications", "PATCH /api/applications/{application_id}": "update_application",
    "DELETE /api/applications/{application_id}": "delete_application", "POST /api/profiles": "create_saved_search", "GET /api/profiles": "list_saved_searches",
    "PATCH /api/profiles/{profile_id}": "update_saved_search", "DELETE /api/profiles/{profile_id}": "delete_saved_search",
    "POST /api/monitoring/enable": "enable_automatic_search", "PATCH /api/monitoring/{profile_id}": "update_automatic_search",
    "DELETE /api/monitoring/{profile_id}": "disable_automatic_search", "GET /api/notifications": "list_notifications",
    "POST /api/notifications/read-all": "mark_notifications_read", "POST /api/notifications/{notification_id}/read": "mark_notifications_read",
    "GET /api/auth/me": "get_account", "GET /api/config": "get_account", "PATCH /api/auth/me/notifications": "update_notification_settings",
    "GET /api/sources": "list_sources", "GET /api/skills": "list_skills",
}
# Signing in happens on the connector's own page, and an app must not manage which apps are connected.
# The user's own contact details, resume and password stay in the app: the consent page does not offer them.
NOT_TOOLS = {"POST /api/auth/register", "POST /api/auth/login", "POST /api/auth/logout", "GET /api/auth/options", "GET /api/health",
             "GET /api/oauth/connections", "DELETE /api/oauth/connections/{connection_id}",
             "GET /api/auth/me/profile", "PUT /api/auth/me/profile", "POST /api/auth/me/password",
             "GET /api/auth/me/resume", "PUT /api/auth/me/resume", "DELETE /api/auth/me/resume", "GET /api/auth/me/resume/file"}


async def test_every_feature_has_a_tool(web, me):
    endpoints = {f"{method.upper()} {path}" for path, item in (await web.get("/api/openapi.json")).json()["paths"].items() for method in item}
    assert endpoints == FEATURES.keys() | NOT_TOOLS
    _, tokens = await connect(web)
    tools = {t["name"]: t for t in (await rpc(web, tokens["access_token"], "tools/list")).json()["result"]["tools"]}
    assert set(FEATURES.values()) <= set(tools) and len(tools) == len(TOOLS)
    for name, tool in tools.items():
        assert tool["title"] and tool["description"] and "readOnlyHint" in tool["annotations"], name
        assert tool["annotations"]["readOnlyHint"] == name.startswith(("get_", "list_")), name
    assert "default" not in json.dumps(tools["update_application"]["inputSchema"])


async def test_whole_job_hunt(web, me, queued, monkeypatch, settings):
    use_sources(monkeypatch, source("good", [{"company": "Alpha"}, {"company": "Beta", "title": "Python Developer", "location": "Remote, India"}, {"company": "Gamma", "title": "Data Engineer"}]))
    call = caller(web, (await connect(web))[1]["access_token"])
    assert "Search for a job role first" in await call("crawl_careers_page", _error=True, url="acme.com/careers")
    started = await call("start_search", criteria={"role": CRITERIA["role"], "experience": "1-2", "skills": ["Python", "Docker"], "locations": ["India"]})
    assert started["status"] == "queued" and (await call("get_search", search_id=started["id"], wait_seconds=1))["status"] == "queued"
    await run_session(queued[0], settings)
    done = await call("get_search", search_id=started["id"], wait_seconds=30)
    assert done["status"] == "completed" and done["jobs_found"] == 3 and done["sources"][0]["name"] == "Good"

    found = await call("list_jobs", search_id=started["id"], new_only=True)
    assert found["total"] == 3 and found["jobs"][0]["sources"][0]["url"].startswith("https://good.example/") and "breakdown" not in found["jobs"][0]["match"]
    ids = {j["company"]: j["id"] for j in found["jobs"]}
    assert [j["company"] for j in (await call("list_jobs", work_modes=["remote"]))["jobs"]] == ["Beta"]
    part = await call("list_jobs", limit=2)
    rest = await call("list_jobs", limit=2, cursor=part["next_cursor"])
    assert [j["id"] for j in part["jobs"] + rest["jobs"]] == [j["id"] for j in found["jobs"]] and rest["next_cursor"] is None
    detail = await call("get_job", job_id=ids["Alpha"])
    assert "PostgreSQL" in detail["required_skills"] and detail["description"] and detail["match"]["breakdown"]

    await call("save_job", job_id=ids["Alpha"])
    assert (await call("list_jobs", saved_only=True))["total"] == 1
    await call("unsave_job", job_id=ids["Alpha"])
    assert (await call("list_jobs", saved_only=True))["total"] == 0
    tracked = await call("track_application", job_id=ids["Alpha"], status="applied", applied_on="2026-12-01", notes="Sent CV")
    changed = await call("update_application", application_id=tracked["id"], changes={"status": "interview", "interview_at": "2027-01-05T10:00:00+05:30"})
    assert changed["status"] == "interview" and changed["applied_on"] == "2026-12-01" and changed["notes"] == "Sent CV"
    assert "applied_on" not in await call("update_application", application_id=tracked["id"], changes={"applied_on": None})
    assert (await call("list_applications", status="interview"))["applications"][0]["job"]["company"] == "Alpha"
    assert "already tracking" in await call("track_application", _error=True, job_id=ids["Alpha"])
    await call("delete_application", application_id=tracked["id"])
    assert (await call("list_applications"))["total"] == 0

    saved = await call("create_saved_search", name="Backend", criteria=done["criteria"])
    changed = await call("update_saved_search", saved_search_id=saved["id"], changes={"name": "Backend India", "posted_within_days": 7})
    assert changed["name"] == "Backend India" and changed["criteria"]["posted_within_days"] == 7 and changed["criteria"]["skills"] == ["Python", "Docker"]
    assert "posted_within_days" not in (await call("update_saved_search", saved_search_id=saved["id"], changes={"posted_within_days": None}))["criteria"]
    assert (await call("enable_automatic_search", saved_search_id=saved["id"], interval_hours=12))["enabled"]
    assert (await call("update_automatic_search", saved_search_id=saved["id"], enabled=False))["enabled"] is False
    assert (await call("list_saved_searches"))[0]["schedule"]["interval_hours"] == 12
    await call("disable_automatic_search", saved_search_id=saved["id"])
    assert (await call("run_saved_search", saved_search_id=saved["id"]))["status"] == "queued" and len(queued) == 2
    assert (await call("crawl_careers_page", url="acme.com/careers"))["criteria"]["page_url"] == "https://acme.com/careers"
    assert len(await call("list_searches")) == 2 and len(await call("list_searches", kind="page")) == 1
    await call("delete_saved_search", saved_search_id=saved["id"])
    assert await call("list_saved_searches") == []

    assert (await call("update_notification_settings", changes={"new_match": True}))["notification_preferences"]["new_match"]
    assert (await call("list_notifications"))["unread"] == 0
    await call("mark_notifications_read")
    assert (await call("list_sources"))[0]["key"] == "good" and "Python" in (await call("list_skills"))["Programming languages"]


async def test_errors_tell_claude_what_to_fix(web, me):
    call = caller(web, (await connect(web))[1]["access_token"])
    assert "This job does not exist" in await call("get_job", _error=True, job_id=999)
    assert "does not exist" in await call("mark_notifications_read", _error=True, notification_id=999)
    assert "job role" in await call("start_search", _error=True, criteria={"role": "??", "experience": "1-2"})
    assert "new_only needs" in await call("list_jobs", _error=True, new_only=True)
    saved = await call("create_saved_search", name="A", criteria=CRITERIA)
    assert "Unsupported currency" in await call("update_saved_search", _error=True, saved_search_id=saved["id"], changes={"salary_currency": "XYZ"})
    assert "web address" in await call("crawl_careers_page", _error=True, url="nonsense")


async def test_users_only_reach_their_own_data(web, me):
    await sign_up(httpx.AsyncClient(transport=web._transport, base_url=f"{BASE}/api"), "other@example.com")
    mine = caller(web, (await connect(web))[1]["access_token"])
    theirs = caller(web, (await connect(web, "other@example.com"))[1]["access_token"])
    saved, started = await mine("create_saved_search", name="Mine", criteria=CRITERIA), await mine("start_search", criteria=CRITERIA)
    assert await theirs("list_saved_searches") == [] and await theirs("list_searches") == []
    for name, arguments in (("get_search", {"search_id": started["id"]}), ("list_jobs", {"search_id": started["id"]}), ("run_saved_search", {"saved_search_id": saved["id"]}),
                            ("delete_saved_search", {"saved_search_id": saved["id"]}), ("update_saved_search", {"saved_search_id": saved["id"], "changes": {"name": "x"}})):
        assert "does not exist" in await theirs(name, _error=True, **arguments), name
