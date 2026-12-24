from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CrawlSession, JobSearchProfile
from app.schemas.search import SearchCriteria

ACTIVE = ("queued", "crawling", "matching")
PAGE = "page"  # the trigger of a session that reads one careers page instead of the job sources


async def active_session(db: AsyncSession, profile_id: int) -> CrawlSession | None:
    return (await db.execute(select(CrawlSession).where(CrawlSession.profile_id == profile_id, CrawlSession.status.in_(ACTIVE), CrawlSession.trigger != PAGE)
                             .order_by(CrawlSession.id.desc()).limit(1))).scalar_one_or_none()


async def create_session(db: AsyncSession, profile: JobSearchProfile, trigger: str, page_url: str | None = None) -> CrawlSession:
    criteria = SearchCriteria.from_profile(profile)
    snapshot = criteria.model_dump() | ({"name": profile.name} if profile.is_saved else {}) | ({"page_url": page_url} if page_url else {})
    session = CrawlSession(user_id=profile.user_id, profile_id=profile.id, trigger=trigger, status="queued", criteria=snapshot, heartbeat_at=datetime.now(UTC))
    db.add(session)
    await db.flush()
    return session


async def active_page_session(db: AsyncSession, user_id: int, page_url: str) -> CrawlSession | None:
    return (await db.execute(select(CrawlSession).where(
        CrawlSession.user_id == user_id, CrawlSession.trigger == PAGE, CrawlSession.status.in_(ACTIVE), CrawlSession.criteria["page_url"].astext == page_url,
    ).order_by(CrawlSession.id.desc()).limit(1))).scalar_one_or_none()
