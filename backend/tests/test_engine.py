import asyncio

import httpx
import openai
import pytest
from sqlalchemy import func, select

from app.core.db import session_scope
from app.models import CrawlSession, CrawlSourceRun, Job, JobMatchResult, JobSearchProfile, JobSourceLink, User
from app.services.discovery import engine, monitoring
from app.services.discovery.engine import build_query, run_session
from app.services.discovery.sessions import create_session
from tests.factories import criteria
from tests.fakes import fake_matcher, source, use_sources

pytestmark = pytest.mark.usefixtures("infra")


async def new_session(trigger="manual", profile_id=None, **overrides) -> int:
    async with session_scope() as db:
        if profile_id is None:
            user = User(email=f"u{(await db.execute(select(func.count()).select_from(User))).scalar_one()}@example.com", password_hash="x", notification_preferences={})
            db.add(user)
            await db.flush()
            profile = JobSearchProfile(user_id=user.id, name="Mine", **criteria(**overrides).profile_columns())
            db.add(profile)
            await db.flush()
        else:
            profile = await db.get(JobSearchProfile, profile_id)
        return (await create_session(db, profile, trigger)).id


async def load(session_id):
    async with session_scope() as db:
        session = await db.get(CrawlSession, session_id)
        runs = {r.source_key: r for r in (await db.execute(select(CrawlSourceRun).where(CrawlSourceRun.session_id == session_id))).scalars()}
        jobs = (await db.execute(select(func.count()).select_from(Job))).scalar_one()
        return session, runs, jobs


async def test_failing_sources_do_not_stop_the_search(monkeypatch, settings):
    use_sources(monkeypatch,
                source("good", [{}, {"title": "Python Developer", "company": "Beta"}, {"title": "Chef", "company": "Cafe"}]),
                source("down", [], fail="down.example could not be reached"), source("crash", [], fail="crash"), source("nokey", [], unavailable="Needs credentials: KEY"),
                source("half", [{"company": "Gamma"}], fail_after="half.example is rate limiting requests"), source("warned", [{"company": "Delta"}], warn="one board missing"))
    session_id = await new_session()
    await run_session(session_id, settings)
    session, runs, jobs = await load(session_id)
    assert {k: r.status for k, r in runs.items()} == {"good": "succeeded", "down": "failed", "crash": "failed", "nokey": "skipped", "half": "partial", "warned": "partial"}
    assert session.status == "partial"  # never "completed" when a source failed
    assert (session.listings_scanned, session.jobs_found, session.jobs_new, jobs) == (5, 4, 4, 4)
    assert (runs["good"].listings_scanned, runs["good"].jobs_kept) == (3, 2)  # the chef is counted as scanned, not as found
    assert runs["down"].message == "down.example could not be reached" and "surprise" not in runs["crash"].message
    assert session.ai_status == "disabled" and session.jobs_matched == 4


async def test_a_source_that_cannot_start_does_not_stop_the_search(monkeypatch, settings):
    broken = source("broken", [])

    def crash(self):
        raise AttributeError("'Settings' object has no attribute 'boards'")

    monkeypatch.setattr(broken, "get_source_status", crash)
    use_sources(monkeypatch, source("good", [{}]), broken)
    session_id = await new_session(locations=["Kerala"])
    await run_session(session_id, settings)
    session, runs, _ = await load(session_id)
    assert {k: r.status for k, r in runs.items()} == {"good": "succeeded", "broken": "failed"}
    assert session.status == "partial" and session.jobs_found == 1


async def test_all_sources_failing_is_a_failed_search(monkeypatch, settings):
    use_sources(monkeypatch, source("down", [], fail="no"), source("off", [], unavailable="Disabled"))
    session_id = await new_session()
    await run_session(session_id, settings)
    session, _, _ = await load(session_id)
    assert session.status == "failed" and session.error


async def test_slow_source_is_stopped_and_keeps_its_results(monkeypatch, settings):
    use_sources(monkeypatch, source("slow", [{"company": f"Company {i}"} for i in range(200)], delay=0.05), source("good", [{"company": "Quick"}]))
    session_id = await new_session()
    await run_session(session_id, settings.model_copy(update={"crawl_source_timeout": 0.6}))
    session, runs, _ = await load(session_id)
    assert runs["slow"].status == "partial" and "Stopped after" in runs["slow"].message and runs["slow"].jobs_kept > 0
    assert runs["good"].status == "succeeded" and session.status == "partial"


async def test_duplicates_across_concurrent_sources_become_one_job(monkeypatch, settings):
    use_sources(monkeypatch, source("one", [{}]), source("two", [{"company": "ACME Inc."}]), source("three", [{"title": "Back-End Developer"}]))
    session_id = await new_session()
    await run_session(session_id, settings)
    session, _, jobs = await load(session_id)
    async with session_scope() as db:
        links = (await db.execute(select(JobSourceLink.source_key).order_by(JobSourceLink.source_key))).scalars().all()
    assert jobs == 1 and session.jobs_found == 1 and links == ["one", "three", "two"]


async def test_many_parallel_writers_do_not_deadlock(monkeypatch, settings):
    use_sources(monkeypatch, *(source(f"s{n}", [{"company": f"Company {n}-{i}"} for i in range(30)], delay=0.002) for n in range(8)))
    session_id = await new_session()
    await run_session(session_id, settings.model_copy(update={"crawl_concurrency": 8}))
    session, _, jobs = await load(session_id)
    assert session.status == "completed" and jobs == 240 and session.jobs_found == 240


async def test_exclusions_and_date_filter(monkeypatch, settings):
    from datetime import UTC, datetime, timedelta
    old = datetime.now(UTC) - timedelta(days=40)
    use_sources(monkeypatch, source("good", [{"company": "Blocked Ltd"}, {"company": "Old", "posted_at": old}, {"company": "Undated"}, {"company": "Closed", "expires_at": old}]))
    session_id = await new_session(excluded_companies=["blocked"], posted_within_days=7)
    await run_session(session_id, settings)
    async with session_scope() as db:
        assert (await db.execute(select(Job.company))).scalars().all() == ["Undated"]


async def test_ai_results_are_cached_until_something_changes(monkeypatch, settings):
    items = [{}, {"title": "Python Developer", "company": "Beta"}]
    use_sources(monkeypatch, source("good", items))
    matcher, calls = fake_matcher(settings)
    first = await new_session()
    await run_session(first, settings, matcher=matcher)
    session, _, _ = await load(first)
    assert session.ai_status == "used" and session.jobs_ai_analyzed == 2 and calls == {"match": 1, "titles": 1}
    second = await new_session(profile_id=session.profile_id)
    await run_session(second, settings, matcher=matcher)
    assert calls == {"match": 1, "titles": 1}  # nothing changed, so nothing was paid for again
    assert (await load(second))[0].jobs_new == 0
    items[0]["description_html"] = "<p>Requirements: 1 year of experience with Python and Kafka</p>"
    third = await new_session(profile_id=session.profile_id)
    await run_session(third, settings, matcher=matcher)
    assert calls["match"] == 2
    async with session_scope() as db:
        assert set((await db.execute(select(JobMatchResult.method))).scalars()) == {"ai"}


async def test_search_still_ranks_jobs_when_ai_is_down(monkeypatch, settings):
    use_sources(monkeypatch, source("good", [{}]))
    matcher, _ = fake_matcher(settings, error=openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com")))
    session_id = await new_session()
    await run_session(session_id, settings, matcher=matcher)
    session, _, _ = await load(session_id)
    async with session_scope() as db:
        match = (await db.execute(select(JobMatchResult))).scalar_one()
    assert session.status == "completed" and session.ai_status == "unavailable"
    assert match.method == "rules" and match.score >= 75 and match.explanation


async def test_resuming_an_interrupted_search_skips_finished_sources(monkeypatch, settings):
    done, todo = source("done", [{}]), source("todo", [{"company": "Beta"}])
    use_sources(monkeypatch, done, todo)
    session_id = await new_session()
    async with session_scope() as db:
        from app.services.discovery.engine import sync_sources
        await sync_sources(db)
        db.add_all([CrawlSourceRun(session_id=session_id, source_key="done", status="succeeded"), CrawlSourceRun(session_id=session_id, source_key="todo", status="running")])
    await run_session(session_id, settings)
    assert (done.runs, todo.runs) == (0, 1)
    assert (await load(session_id))[0].status == "completed"
    await run_session(session_id, settings)  # a finished search is never run twice
    assert todo.runs == 1


def test_query_expands_titles_and_respects_worldwide():
    query = build_query(criteria(locations=["Bengaluru", "Germany"]), ["Server-side Developer"])
    assert query.countries == ("India", "Germany") and "Backend Developer" in query.titles and "Server-side Developer" in query.titles
    assert build_query(criteria(locations=["India", "Worldwide"]), []).countries == ()
    assert build_query(criteria(locations=["India", "Remote Worldwide"]), []).countries == ("India",)
    assert build_query(criteria(locations=["Remote Worldwide"]), []).countries == ()


async def test_reaching_the_limit_closes_the_source(monkeypatch, settings):
    Endless = source("endless", [{"company": f"Company {i}"} for i in range(50)])
    closed = []
    original = Endless.search_jobs

    async def search_jobs(self, query):
        try:
            async for item in original(self, query):
                yield item
        finally:
            closed.append(True)

    Endless.search_jobs = search_jobs
    use_sources(monkeypatch, Endless)
    session_id = await new_session()
    await run_session(session_id, settings.model_copy(update={"crawl_max_jobs_per_source": 5}))
    _, runs, jobs = await load(session_id)
    assert jobs == 5 and closed == [True]
    assert runs["endless"].status == "partial" and "limit of 5" in runs["endless"].message


async def test_lock_is_renewed_while_running_and_expires_after_a_crash(monkeypatch, settings):
    assert engine.HEARTBEAT_SECONDS * 3 < engine.LOCK_SECONDS < monitoring.STALE_AFTER.total_seconds()
    monkeypatch.setattr(engine, "LOCK_SECONDS", 0.6)
    monkeypatch.setattr(engine, "HEARTBEAT_SECONDS", 0.1)
    Slow = source("slow", [{}])
    started = []
    original = Slow.search_jobs

    async def search_jobs(self, query):
        started.append(True)
        await asyncio.sleep(1.5 if len(started) == 1 else 0)
        async for item in original(self, query):
            yield item

    Slow.search_jobs = search_jobs
    use_sources(monkeypatch, Slow)
    session_id = await new_session()
    first = asyncio.create_task(run_session(session_id, settings))
    await asyncio.sleep(1.1)  # longer than the lock lasts without renewal
    await run_session(session_id, settings)
    assert len(started) == 1
    await first
    assert (await load(session_id))[0].status == "completed"

    # A dead worker never releases its lock. The search can continue once it runs out.
    session_id = await new_session()
    assert await engine.get_redis().lock(f"session-lock:{session_id}", timeout=engine.LOCK_SECONDS, blocking=False).acquire()
    await run_session(session_id, settings)
    assert len(started) == 1
    await asyncio.sleep(0.7)
    await run_session(session_id, settings)
    assert (await load(session_id))[0].status == "completed"
