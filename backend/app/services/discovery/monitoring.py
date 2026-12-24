"""Scheduled work: due searches, crash recovery, expiry checks and clean-up."""
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.db import session_scope
from app.core.logging import log
from app.models import CrawlSession, Job, JobApplication, JobMatchResult, JobSourceLink, SavedJob, ScheduledSearch, User
from app.services.crawling.fetcher import Fetcher
from app.services.discovery.sessions import ACTIVE, active_session, create_session
from app.services.notifications.service import notify, notify_failure, preferences
from app.sources.base import all_sources

STALE_AFTER = timedelta(minutes=5)
MAX_ATTEMPTS = 3


async def dispatch_due_searches() -> list[int]:
    """Create sessions for schedules that are due. Row locks keep two schedulers from starting the same one."""
    now = datetime.now(UTC)
    started: list[int] = []
    async with session_scope() as db:
        due = (await db.execute(select(ScheduledSearch).where(ScheduledSearch.enabled, ScheduledSearch.next_run_at <= now).options(
            selectinload(ScheduledSearch.profile)).order_by(ScheduledSearch.next_run_at).limit(50).with_for_update(skip_locked=True))).scalars().all()
        for schedule in due:
            # Missed runs are not replayed: the next one is counted from now.
            schedule.last_run_at, schedule.next_run_at = now, now + timedelta(hours=schedule.interval_hours)
            if await active_session(db, schedule.profile_id) is None:
                started.append((await create_session(db, schedule.profile, "scheduled")).id)
    return started


async def recover_stale_sessions() -> list[int]:
    """Find searches whose worker died. Returns the ones to queue again; repeated failures are closed."""
    now = datetime.now(UTC)
    retry: list[int] = []
    async with session_scope() as db:
        stale = (await db.execute(select(CrawlSession).where(CrawlSession.status.in_(ACTIVE), CrawlSession.heartbeat_at < now - STALE_AFTER)
                                  .with_for_update(skip_locked=True))).scalars().all()
        for session in stale:
            if session.attempts >= MAX_ATTEMPTS:
                session.status, session.finished_at = "failed", now
                session.error = "The search was interrupted several times and was stopped."
                if session.trigger == "scheduled":
                    await notify_failure(db, session, session.error)
            else:
                session.heartbeat_at = now
                retry.append(session.id)
    return retry


async def check_listings(settings: Settings, fetcher: Fetcher | None = None, limit: int = 60) -> dict[str, int]:
    """Expire jobs that have closed, and warn users about tracked jobs that close soon."""
    now = datetime.now(UTC)
    counts = {"expired": 0, "checked": 0, "warned": 0}
    async with session_scope() as db:
        for condition, reason in (
            (Job.expires_at < now, "Its closing date has passed"),
            (Job.last_seen_at < now - timedelta(days=settings.unseen_job_expiry_days), f"Not seen on any source for {settings.unseen_job_expiry_days} days"),
        ):
            result = await db.execute(update(Job).where(Job.status == "active", condition).values(status="expired", expired_reason=reason))
            counts["expired"] += result.rowcount
        tracked = or_(exists().where(SavedJob.job_id == Job.id), exists().where(JobApplication.job_id == Job.id),
                      exists().where(JobMatchResult.job_id == Job.id, JobMatchResult.score >= settings.relevant_match_threshold))
        links = (await db.execute(select(JobSourceLink.id, JobSourceLink.source_key, JobSourceLink.external_id).join(Job).where(
            Job.status == "active", JobSourceLink.is_open, tracked, JobSourceLink.last_seen_at < now - timedelta(hours=20),
            or_(JobSourceLink.last_checked_at.is_(None), JobSourceLink.last_checked_at < now - timedelta(hours=24)),
        ).order_by(JobSourceLink.last_checked_at.nulls_first(), JobSourceLink.id).limit(limit))).all()
    own = fetcher is None
    fetcher = fetcher or Fetcher(settings)
    try:
        adapters = {k: cls(fetcher, settings) for k, cls in all_sources().items()}
        semaphore = asyncio.Semaphore(settings.crawl_concurrency)

        async def check(link) -> tuple[int, bool | None]:
            adapter = adapters.get(link.source_key)
            if adapter is None or not adapter.get_source_status().available:
                return link.id, None
            async with semaphore:
                try:
                    return link.id, await adapter.check_open(link.external_id)
                except Exception as exc:  # noqa: BLE001 - one bad link must not stop the rest
                    log.warning("listing_check_failed", source=link.source_key, error=type(exc).__name__)
                    return link.id, None

        results = await asyncio.gather(*(check(link) for link in links))
    finally:
        if own:
            await fetcher.aclose()
    async with session_scope() as db:
        for link_id, is_open in results:
            await db.execute(update(JobSourceLink).where(JobSourceLink.id == link_id).values(last_checked_at=now, **({} if is_open is None else {"is_open": is_open})))
            counts["checked"] += is_open is not None
        closed = [link_id for link_id, is_open in results if is_open is False]
        if closed:
            result = await db.execute(update(Job).where(
                Job.status == "active", Job.id.in_(select(JobSourceLink.job_id).where(JobSourceLink.id.in_(closed))),
                ~exists().where(JobSourceLink.job_id == Job.id, JobSourceLink.is_open),
            ).values(status="expired", expired_reason="The source has closed this listing").execution_options(synchronize_session=False))
            counts["expired"] += result.rowcount
        counts["warned"] = await _warn_expiring(db, now)
    return counts


async def _warn_expiring(db, now: datetime) -> int:
    interested = select(SavedJob.user_id, SavedJob.job_id).union(
        select(JobApplication.user_id, JobApplication.job_id).where(JobApplication.status.in_(("interested", "saved")))).subquery()
    rows = (await db.execute(select(User, Job).join(interested, interested.c.user_id == User.id).join(Job, Job.id == interested.c.job_id).where(
        Job.status == "active", Job.expires_at.between(now, now + timedelta(days=3))))).all()
    warned = 0
    for user, job in rows:
        if preferences(user)["expiring"]:
            warned += await notify(db, user.id, "expiring", f"Closing soon: {job.title} at {job.company}", f"This listing closes on {job.expires_at:%d %b %Y}.",
                                   f"expiring:{job.id}", job.id)
    return warned


async def purge_raw_payloads(settings: Settings) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=settings.raw_payload_retention_days)
    async with session_scope() as db:
        result = await db.execute(update(JobSourceLink).where(JobSourceLink.raw_payload.is_not(None), JobSourceLink.last_seen_at < cutoff)
                                  .values(raw_payload=None, updated_at=func.now()))
        return result.rowcount
