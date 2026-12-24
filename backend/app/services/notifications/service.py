from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import CrawlSession, Job, JobMatchResult, Notification, User

TYPES = ("new_match", "high_match", "saved_search", "expiring", "search_failed")
DEFAULT_PREFERENCES = {"new_match": False, "high_match": True, "saved_search": True, "expiring": True, "search_failed": True}


def preferences(user: User) -> dict[str, bool]:
    return DEFAULT_PREFERENCES | {k: bool(v) for k, v in (user.notification_preferences or {}).items() if k in TYPES}


async def notify(db: AsyncSession, user_id: int, type_: str, title: str, body: str, dedupe_key: str, job_id: int | None = None, session_id: int | None = None) -> bool:
    """Create a notification once. A repeated dedupe key is ignored."""
    result = await db.execute(insert(Notification).values(
        user_id=user_id, type=type_, title=title[:300], body=body, dedupe_key=dedupe_key, job_id=job_id, session_id=session_id,
    ).on_conflict_do_nothing(index_elements=["user_id", "dedupe_key"]).returning(Notification.id))
    return result.first() is not None


async def notify_search_results(db: AsyncSession, session: CrawlSession, fresh_job_ids: list[int], settings: Settings) -> int:
    """Announce jobs this profile has not seen before. Called for scheduled searches only."""
    user = await db.get(User, session.user_id)
    prefs = preferences(user)
    rows = (await db.execute(select(Job.id, Job.title, Job.company, JobMatchResult.score).join(JobMatchResult, JobMatchResult.job_id == Job.id).where(
        JobMatchResult.profile_id == session.profile_id, Job.id.in_(fresh_job_ids), Job.status == "active",
        JobMatchResult.score >= settings.relevant_match_threshold).order_by(JobMatchResult.score.desc()))).all() if fresh_job_ids else []
    announced = 0
    for row in rows:
        high = row.score >= settings.high_match_threshold
        type_ = "high_match" if high and prefs["high_match"] else "new_match"
        if prefs[type_]:
            announced += await notify(db, user.id, type_, f"{row.title} at {row.company}", f"{row.score}% match for “{session.criteria['role']}”.",
                                      f"job:{row.id}", row.id, session.id)
    if rows and prefs["saved_search"]:
        count = len(rows)
        await notify(db, user.id, "saved_search", f"{count} new matching {'job' if count == 1 else 'jobs'} for “{session.criteria.get('name') or session.criteria['role']}”",
                     "Found by your scheduled search.", f"session:{session.id}", session_id=session.id)
    return announced


async def notify_failure(db: AsyncSession, session: CrawlSession, reason: str) -> None:
    user = await db.get(User, session.user_id)
    if preferences(user)["search_failed"]:
        await notify(db, user.id, "search_failed", f"Scheduled search for “{session.criteria['role']}” failed", reason, f"failed:{session.id}", session_id=session.id)
