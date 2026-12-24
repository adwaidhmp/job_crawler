from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.db import session_scope
from app.models import CrawlSession, Job, JobSourceLink, Notification, SavedJob, ScheduledSearch, User
from app.services.discovery import monitoring
from app.services.discovery.engine import run_session
from tests.fakes import source, use_sources
from tests.test_engine import load, new_session

pytestmark = pytest.mark.usefixtures("infra")


async def notifications():
    async with session_scope() as db:
        return [(n.type, n.job_id) for n in (await db.execute(select(Notification).order_by(Notification.id))).scalars()]


async def schedule(profile_id, **values):
    async with session_scope() as db:
        db.add(ScheduledSearch(profile_id=profile_id, interval_hours=6, **{"enabled": True, "next_run_at": datetime.now(UTC) - timedelta(hours=30)} | values))


async def test_due_searches_start_once(monkeypatch, settings):
    session, _, _ = await load(await new_session())
    async with session_scope() as db:
        await db.execute(update(CrawlSession).values(status="completed"))
    await schedule(session.profile_id)
    started = await monitoring.dispatch_due_searches()
    assert len(started) == 1
    assert await monitoring.dispatch_due_searches() == []
    async with session_scope() as db:
        row = (await db.execute(select(ScheduledSearch))).scalar_one()
        assert timedelta(hours=5.9) < row.next_run_at - datetime.now(UTC) <= timedelta(hours=6)  # missed runs are not replayed
        assert (await db.get(CrawlSession, started[0])).trigger == "scheduled"


async def test_paused_schedule_and_running_search_are_left_alone():
    session, _, _ = await load(await new_session())
    await schedule(session.profile_id)
    assert await monitoring.dispatch_due_searches() == []  # its manual search is still queued
    async with session_scope() as db:
        await db.execute(update(CrawlSession).values(status="completed"))
        await db.execute(update(ScheduledSearch).values(enabled=False, next_run_at=datetime.now(UTC) - timedelta(hours=1)))
    assert await monitoring.dispatch_due_searches() == []


async def test_new_jobs_are_announced_exactly_once(monkeypatch, settings):
    items = [{}]
    use_sources(monkeypatch, source("good", items))
    manual = await new_session()
    await run_session(manual, settings)
    assert await notifications() == []  # the user is watching a manual search
    profile_id = (await load(manual))[0].profile_id
    await run_session(await new_session("scheduled", profile_id), settings)
    assert await notifications() == []  # nothing new
    items.append({"company": "Beta"})
    for _ in range(2):
        await run_session(await new_session("scheduled", profile_id), settings)
    assert [t for t, _ in await notifications()] == ["high_match", "saved_search"]


async def test_failed_scheduled_search_is_reported_and_preferences_are_respected(monkeypatch, settings):
    use_sources(monkeypatch, source("down", [], fail="no"))
    first = await new_session("scheduled")
    await run_session(first, settings)
    assert [t for t, _ in await notifications()] == ["search_failed"]
    async with session_scope() as db:
        await db.execute(update(User).values(notification_preferences={"search_failed": False}))
    await run_session(await new_session("scheduled", (await load(first))[0].profile_id), settings)
    assert len(await notifications()) == 1


async def test_interrupted_searches_are_retried_then_closed():
    session_id = await new_session()
    async with session_scope() as db:
        await db.execute(update(CrawlSession).values(status="crawling", attempts=1, heartbeat_at=datetime.now(UTC) - timedelta(minutes=10)))
    assert await monitoring.recover_stale_sessions() == [session_id]
    assert await monitoring.recover_stale_sessions() == []  # its heartbeat was refreshed
    async with session_scope() as db:
        await db.execute(update(CrawlSession).values(attempts=3, heartbeat_at=datetime.now(UTC) - timedelta(minutes=10)))
    assert await monitoring.recover_stale_sessions() == []
    assert (await load(session_id))[0].status == "failed"


async def test_closed_and_expiring_listings(monkeypatch, settings):
    Fake = source("good", [{"company": n} for n in ("Closed", "Open", "Passed", "Soon")])

    async def check_open(self, external_id):
        return {"0": False, "1": True}.get(external_id)

    Fake.check_open = check_open
    use_sources(monkeypatch, Fake)
    await run_session(await new_session(), settings)
    now = datetime.now(UTC)
    async with session_scope() as db:
        jobs = {j.company: j for j in (await db.execute(select(Job))).scalars()}
        user = (await db.execute(select(User))).scalar_one()
        jobs["Passed"].expires_at, jobs["Soon"].expires_at = now - timedelta(days=1), now + timedelta(days=2)
        db.add(SavedJob(user_id=user.id, job_id=jobs["Soon"].id))
        await db.execute(update(JobSourceLink).values(last_seen_at=now - timedelta(days=2)))
        soon = jobs["Soon"].id
    counts = await monitoring.check_listings(settings, fetcher=object())
    assert counts == {"expired": 2, "checked": 2, "warned": 1}
    await monitoring.check_listings(settings, fetcher=object())
    assert await notifications() == [("expiring", soon)]
    async with session_scope() as db:
        status = dict((await db.execute(select(Job.company, Job.status))).tuples().all())
    assert status == {"Closed": "expired", "Open": "active", "Passed": "expired", "Soon": "active"}


async def test_raw_payloads_are_purged_after_retention(monkeypatch, settings):
    use_sources(monkeypatch, source("good", [{}, {"company": "Beta"}]))
    await run_session(await new_session(), settings)
    async with session_scope() as db:
        await db.execute(update(JobSourceLink).where(JobSourceLink.id == 1).values(last_seen_at=datetime.now(UTC) - timedelta(days=30)))
    assert await monitoring.purge_raw_payloads(settings) == 1
