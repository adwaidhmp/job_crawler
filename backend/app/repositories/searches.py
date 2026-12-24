from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.models import CrawlSession, CrawlSessionJob, JobMatchResult
from app.repositories.jobs import source_name
from app.schemas.api import SearchOut, SourceRunOut


async def search_out(db: AsyncSession, session_id: int, user_id: int) -> SearchOut | None:
    session = (await db.execute(select(CrawlSession).where(CrawlSession.id == session_id, CrawlSession.user_id == user_id).options(
        selectinload(CrawlSession.source_runs), selectinload(CrawlSession.profile)).execution_options(populate_existing=True))).scalar_one_or_none()
    if session is None:
        return None
    settings = get_settings()
    relevant, high = (await db.execute(select(
        func.count().filter(JobMatchResult.score >= settings.relevant_match_threshold), func.count().filter(JobMatchResult.score >= settings.high_match_threshold),
    ).select_from(CrawlSessionJob).join(JobMatchResult, (JobMatchResult.job_id == CrawlSessionJob.job_id) & (JobMatchResult.profile_id == session.profile_id))
        .where(CrawlSessionJob.session_id == session_id))).one()
    runs = [SourceRunOut(name=source_name(r.source_key), **{n: getattr(r, n) for n in SourceRunOut.model_fields if n != "name"}) for r in session.source_runs]
    count = lambda s: sum(r.status == s for r in runs)  # noqa: E731
    names = ("id", "profile_id", "trigger", "status", "criteria", "listings_scanned", "jobs_found", "jobs_new", "jobs_ai_analyzed", "ai_status", "error",
             "created_at", "started_at", "finished_at")
    return SearchOut(**{n: getattr(session, n) for n in names}, profile_saved=session.profile.is_saved, jobs_relevant=relevant, jobs_high_match=high,
                     sources_succeeded=count("succeeded"), sources_partial=count("partial"), sources_failed=count("failed"), sources_skipped=count("skipped"), sources=runs)
