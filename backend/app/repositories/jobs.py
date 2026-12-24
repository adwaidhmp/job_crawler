"""Read queries for jobs together with the user's match, saved and application state."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models import CompanyContacts, CrawlSessionJob, Job, JobApplication, JobMatchResult, JobSearchProfile, JobSourceLink, SavedJob
from app.repositories.cursor import Key, fetch
from app.schemas.api import JobOut, JobPage, MatchOut, SortKey, SourceLinkOut
from app.services.contacts.service import contacts_of, contacts_out
from app.sources.base import all_sources


@dataclass
class JobFilters:
    q: str | None = None
    min_score: int | None = None
    max_score: int | None = None
    max_experience: float | None = None
    location: str | None = None
    work_mode: list[str] | None = None
    employment_type: list[str] | None = None
    company: str | None = None
    source: list[str] | None = None
    min_salary_usd: float | None = None
    posted_within_days: int | None = None
    new_only: bool = False
    saved_only: bool = False
    include_expired: bool = False
    include_dismissed: bool = False


def band(score: int) -> str:
    return "excellent" if score >= 90 else "strong" if score >= 75 else "potential" if score >= 60 else "low"


def source_name(key: str) -> str:
    cls = all_sources().get(key)
    return cls.info.name if cls else key


def match_out(match: JobMatchResult) -> MatchOut:
    names = ("profile_id", "score", "method", "breakdown", "matched_skills", "missing_skills", "explanation", "concerns", "recommended_action", "updated_at")
    return MatchOut(band=band(match.score), model=match.model.partition("#")[0] if match.model else None, **{n: getattr(match, n) for n in names})


def job_fields(job: Job, contacts: CompanyContacts | None = None) -> dict:
    names = [n for n in JobOut.model_fields if n not in ("sources", "match", "is_new", "is_saved", "application_status", "contacts")]
    links = [SourceLinkOut(source_key=x.source_key, source_name=source_name(x.source_key), url=x.url, apply_url=x.apply_url, is_open=x.is_open, last_seen_at=x.last_seen_at)
             for x in job.links]
    return {n: getattr(job, n) for n in names} | {"sources": links, "contacts": contacts_out(job, contacts)}


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


def _conditions(f: JobFilters, match) -> list:
    where = []
    if f.q:
        term = f"%{_escape(f.q)}%"
        where.append(or_(Job.title.ilike(term), Job.company.ilike(term), Job.description.ilike(term)))
    if f.min_score is not None:
        where.append(match.score >= f.min_score)
    if f.max_score is not None:
        where.append(match.score <= f.max_score)
    if f.max_experience is not None:  # jobs that do not state a requirement stay visible
        where.append(or_(Job.experience_min.is_(None), Job.experience_min <= f.max_experience))
    if f.location:
        where.append(Job.location.ilike(f"%{_escape(f.location)}%"))
    if f.work_mode:
        known = [m for m in f.work_mode if m != "unknown"]
        where.append(or_(Job.work_mode.in_(known), Job.work_mode.is_(None) if "unknown" in f.work_mode else False))
    if f.employment_type:
        where.append(Job.employment_type.in_(f.employment_type))
    if f.company:
        where.append(Job.company.ilike(f"%{_escape(f.company)}%"))
    if f.source:
        where.append(exists().where(JobSourceLink.job_id == Job.id, JobSourceLink.source_key.in_(f.source)))
    if f.min_salary_usd is not None:
        where.append(Job.salary_usd_annual >= f.min_salary_usd)
    if f.posted_within_days:
        where.append(Job.posted_at >= datetime.now(UTC) - timedelta(days=f.posted_within_days))
    if not f.include_expired:
        where.append(Job.status == "active")
    return where


def _keys(sort: SortKey, match) -> list[Key]:
    return {
        "match": [Key(match.score), Key(Job.posted_at, nullable=True)],
        "newest": [Key(Job.posted_at, nullable=True)],
        "experience": [Key(Job.experience_min, descending=False, nullable=True), Key(match.score)],
        "salary": [Key(Job.salary_usd_annual, nullable=True), Key(match.score)],
        "company": [Key(func.lower(Job.company, type_=String), descending=False), Key(match.score)],
    }[sort] + [Key(Job.id)]


async def list_jobs(db: AsyncSession, user_id: int, filters: JobFilters, sort: SortKey, cursor: str | None, limit: int,
                    session_id: int | None = None, profile_id: int | None = None) -> JobPage:
    """Matched jobs of one search, one profile, or (best match per job) all of the user's profiles."""
    owned = select(JobSearchProfile.id).where(JobSearchProfile.user_id == user_id)
    if profile_id is not None:
        owned = owned.where(JobSearchProfile.id == profile_id)
    best = select(JobMatchResult).where(JobMatchResult.profile_id.in_(owned)).distinct(JobMatchResult.job_id).order_by(
        JobMatchResult.job_id, JobMatchResult.score.desc(), JobMatchResult.id).subquery()
    match = aliased(JobMatchResult, best)
    base = select(Job, match, SavedJob.job_id.label("saved"), JobApplication.status.label("application")).join(match, match.job_id == Job.id).outerjoin(
        SavedJob, and_(SavedJob.job_id == Job.id, SavedJob.user_id == user_id)).outerjoin(
        JobApplication, and_(JobApplication.job_id == Job.id, JobApplication.user_id == user_id))
    if session_id is not None:
        base = base.join(CrawlSessionJob, and_(CrawlSessionJob.job_id == Job.id, CrawlSessionJob.session_id == session_id)).add_columns(CrawlSessionJob.is_new)
        if filters.new_only:
            base = base.where(CrawlSessionJob.is_new)
    base = base.where(*_conditions(filters, match))
    if filters.saved_only:
        base = base.where(SavedJob.job_id.is_not(None))
    if not filters.include_dismissed:
        base = base.where(or_(JobApplication.status.is_(None), JobApplication.status != "not_interested"))
    total = (await db.execute(select(func.count()).select_from(base.with_only_columns(Job.id).order_by(None).subquery()))).scalar_one()
    names = base.with_only_columns(Job.company).order_by(None).subquery().c.company
    companies = list((await db.execute(select(names).distinct().order_by(names).limit(200))).scalars())
    rows, next_cursor = await fetch(db, base.options(selectinload(Job.links)), sort, _keys(sort, match), cursor, limit)
    contacts = await contacts_of(db, [r[0] for r in rows])
    items = [JobOut(**job_fields(r[0], contacts.get(r[0].company_norm)), match=match_out(r[1]), is_saved=r.saved is not None, application_status=r.application,
                    is_new=bool(getattr(r, "is_new", False))) for r in rows]
    return JobPage(items=items, total=total, next_cursor=next_cursor, companies=companies)


async def best_match(db: AsyncSession, user_id: int, job_id: int, profile_id: int | None = None) -> JobMatchResult | None:
    query = select(JobMatchResult).join(JobSearchProfile).where(JobSearchProfile.user_id == user_id, JobMatchResult.job_id == job_id)
    if profile_id is not None:
        query = query.where(JobMatchResult.profile_id == profile_id)
    return (await db.execute(query.order_by(JobMatchResult.score.desc(), JobMatchResult.id).limit(1))).scalar_one_or_none()
