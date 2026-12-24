"""Tests use a real PostgreSQL and Redis, but never the internet or a real AI provider.

TEST_DATABASE_URL must allow CREATE DATABASE; each pytest-xdist worker gets its own database and Redis index.
"""
import os
import re

import psycopg
import pytest
from sqlalchemy.engine import make_url

WORKER = int(re.sub(r"\D", "", os.environ.get("PYTEST_XDIST_WORKER", "gw0")) or 0)
_admin = make_url(os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://jobhunter:jobhunter@127.0.0.1:55432/postgres"))
_name = f"jobhunter_test_{WORKER}"
_redis = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:56379")

os.environ.update({
    "ENVIRONMENT": "test", "DATABASE_URL": _admin.set(database=_name).render_as_string(hide_password=False), "REDIS_URL": f"{_redis}/{2 + WORKER % 13}",
    "JWT_SECRET": "test-secret-" + "x" * 32, "RATE_LIMIT_AUTH_PER_MINUTE": "1000", "RATE_LIMIT_SEARCH_PER_HOUR": "1000",
    # Empty values win over a developer's .env, so tests can never use real credentials.
    "OPENAI_API_KEY": "", "ADZUNA_APP_ID": "", "ADZUNA_APP_KEY": "", "JOOBLE_API_KEY": "", "BRAVE_SEARCH_API_KEY": "", "CAREER_PAGE_URLS": "",
    "CRAWL_MAX_RETRIES": "0", "ALLOW_REGISTRATION": "true", "PUBLIC_URL": "https://jobs.example.com", "OAUTH_REDIRECT_HOSTS": "claude.ai,claude.com",
})

import httpx  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import dispose_engine, init_engine, session_scope  # noqa: E402
from app.core.redis import close_redis, get_redis  # noqa: E402
from app.models import Base  # noqa: E402


@pytest.fixture(scope="session")
def database():
    with psycopg.connect(_admin.set(drivername="postgresql").render_as_string(hide_password=False), autocommit=True) as connection:
        connection.execute(f'DROP DATABASE IF EXISTS "{_name}" WITH (FORCE)')
        connection.execute(f'CREATE DATABASE "{_name}"')
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
async def infra(database):
    """Clean database and Redis for one test."""
    init_engine(null_pool=True)
    async with session_scope() as db:
        await db.execute(text("TRUNCATE " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " RESTART IDENTITY CASCADE"))
    await get_redis().flushdb()
    yield
    await close_redis()
    await dispose_engine()


@pytest.fixture
async def db(infra):
    async with session_scope() as session:
        yield session


@pytest.fixture
def settings():
    return get_settings().model_copy()


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Any connection that a test did not mock fails at once."""
    from app.services.crawling import safety

    async def refuse(host, port):
        raise AssertionError(f"Test tried to reach {host}")

    monkeypatch.setattr(safety, "resolve_public", refuse)


@pytest.fixture
def queued(monkeypatch):
    from app.api import search
    calls: list[int] = []

    async def fake(session_id):
        calls.append(session_id)

    monkeypatch.setattr(search, "enqueue", fake)
    return calls


@pytest.fixture
async def anon(infra, queued):
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api") as client:
        yield client


async def sign_up(client: httpx.AsyncClient, email: str) -> dict:
    response = await client.post("/auth/register", json={"email": email, "password": "long-enough-password"})
    assert response.status_code == 201, response.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
async def api(anon):
    anon.headers.update(await sign_up(anon, "me@example.com"))
    return anon
