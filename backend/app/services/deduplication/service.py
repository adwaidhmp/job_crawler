"""Stores listings as canonical jobs. The same vacancy on several sites becomes one job with several source links."""
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from rapidfuzz import fuzz
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, JobSkill, JobSourceLink
from app.schemas.jobs_internal import NormalizedJob
from app.utils.taxonomy import annual_usd
from app.utils.text import norm_company, norm_title, norm_url, stable_hash

TITLE_MATCH = 92
DESCRIPTION_MATCH = 80
SHORT_DESCRIPTION = 400  # excerpts are too short for a similarity score to mean anything
_LEVEL = re.compile(r"\b(intern|junior|associate|mid|senior|staff|principal|lead|head|director|manager|i|ii|iii|iv|v|[1-5])\b")


@dataclass
class Ingested:
    job: Job
    is_new: bool
    changed: bool


@dataclass(frozen=True)
class Fingerprint:
    """What decides whether two listings are the same vacancy."""

    title: str
    location: str | None
    countries: tuple[str, ...]
    work_mode: str | None
    description: str


def same_vacancy(a: Fingerprint, b: Fingerprint) -> bool:
    """Compare two listings of the same company. Similar titles alone are never enough."""
    if set(_LEVEL.findall(a.title)) != set(_LEVEL.findall(b.title)):
        return False
    if fuzz.token_sort_ratio(a.title, b.title) < TITLE_MATCH or not _same_place(a, b):
        return False
    if min(len(a.description), len(b.description)) < SHORT_DESCRIPTION:
        return a.title == b.title and _place_is_specific(a, b)
    return fuzz.token_set_ratio(a.description[:3000], b.description[:3000]) >= DESCRIPTION_MATCH and (
        fuzz.ratio(a.description[:1500], b.description[:1500]) >= 55 or fuzz.token_sort_ratio(a.description[:3000], b.description[:3000]) >= DESCRIPTION_MATCH)


def _tokens(value: str | None) -> set[str]:
    noise = {"remote", "hybrid", "onsite", "office", "site", "on", "in", "or", "and", "the", "only", "area", "greater", "city"}
    return set(re.findall(r"[^\W\d_]{2,}", (value or "").lower())) - noise


def _same_place(a: Fingerprint, b: Fingerprint) -> bool:
    if a.work_mode == b.work_mode == "remote":
        return not a.countries or not b.countries or bool(set(a.countries) & set(b.countries))
    left, right = _tokens(a.location), _tokens(b.location)
    return not left or not right or bool(left & right) and (left <= right or right <= left or len(left & right) >= 2)


def _place_is_specific(a: Fingerprint, b: Fingerprint) -> bool:
    return bool(_tokens(a.location) & _tokens(b.location)) or a.work_mode == b.work_mode == "remote"


def content_hash(job: NormalizedJob) -> str:
    """Changes only when something that affects matching changes."""
    fields = ("title", "company", "location", "description", "countries", "remote_scope", "work_mode", "employment_type", "seniority",
              "experience_min", "experience_max", "salary_min", "salary_max", "salary_currency", "salary_period", "category", "education",
              "required_skills", "preferred_skills", "mentioned_skills")
    return stable_hash([getattr(job, f) for f in fields])


def _specific_url(url: str) -> bool:
    """A careers home page shared by many jobs says nothing about which job it is."""
    return bool(re.search(r"\d{4,}|[0-9a-f]{8}-[0-9a-f]{4}|/[^/]*-[^/]*-[^/]*$", url))


async def _find(db: AsyncSession, job: NormalizedJob, company: str, title: str) -> tuple[Job | None, JobSourceLink | None]:
    link = (await db.execute(select(JobSourceLink).where(
        JobSourceLink.source_key == job.source_key, JobSourceLink.external_id == job.external_id))).scalar_one_or_none()
    if link:
        return await db.get(Job, link.job_id), link
    urls = {norm_url(u) for u in (job.apply_url, job.url)}
    urls = [u for u in urls if _specific_url(u)]
    if urls:
        rows = (await db.execute(select(Job).join(JobSourceLink).where(JobSourceLink.url_norm.in_(urls)).limit(5))).scalars().all()
        for row in rows:
            if fuzz.token_set_ratio(row.title_norm, title) >= 85:
                return row, None
    here = Fingerprint(title, job.location, tuple(job.countries), job.work_mode, job.description)
    candidates = (await db.execute(select(Job).where(Job.company_norm == company, Job.status == "active").order_by(Job.id).limit(300))).scalars()
    for row in candidates:
        # Within one source, separate IDs are separate vacancies unless they are word-for-word the same.
        if same_vacancy(here, Fingerprint(row.title_norm, row.location, tuple(row.countries), row.work_mode, row.description)):
            if row.location == job.location or not await _has_source(db, row.id, job.source_key):
                return row, None
    return None, None


async def _has_source(db: AsyncSession, job_id: int, source_key: str) -> bool:
    return (await db.execute(select(JobSourceLink.id).where(JobSourceLink.job_id == job_id, JobSourceLink.source_key == source_key).limit(1))).first() is not None


async def ingest(db: AsyncSession, job: NormalizedJob, payload: dict | None = None) -> Ingested:
    """Insert or update one listing. Call lock_companies first when several workers may be ingesting."""
    now = datetime.now(UTC)
    company, title = norm_company(job.company), norm_title(job.title)
    row, link = await _find(db, job, company, title)
    digest = content_hash(job)
    is_new = row is None
    changed = is_new
    if is_new:
        row = Job(first_seen_at=now, last_seen_at=now)
        _apply(row, job, company, title, digest)
        db.add(row)
        await db.flush()
        await _set_skills(db, row.id, job)
    else:
        row.last_seen_at = now
        if row.status == "expired" and not (job.expires_at and job.expires_at < now):
            row.status, row.expired_reason = "active", None
        first = (await db.execute(select(func.min(JobSourceLink.id)).where(JobSourceLink.job_id == row.id))).scalar()
        primary = link is not None and link.id == first
        # The first source owns the canonical text. Another source replaces it only when it is clearly fuller.
        fuller = not primary and len(job.description) > 1.5 * len(row.description) + 200
        if (primary or fuller) and row.content_hash != digest:
            _apply(row, job, company, title, digest)
            await _set_skills(db, row.id, job)
            changed = True
        elif job.expires_at and primary:
            row.expires_at = job.expires_at
        if row.salary_min is None and row.salary_max is None and (job.salary_min or job.salary_max):
            _apply_salary(row, job)
            changed = True
            row.content_hash = stable_hash([row.content_hash, job.salary_min, job.salary_max])
        row.company_logo = row.company_logo or job.company_logo
    if link is None:
        link = JobSourceLink(job_id=row.id, source_key=job.source_key, external_id=job.external_id)
        db.add(link)
    link.url, link.apply_url, link.url_norm = job.url, job.apply_url, norm_url(job.apply_url)
    link.is_open, link.last_seen_at = True, now
    if payload is not None:
        link.raw_payload = payload
    await db.flush()
    return Ingested(row, is_new, changed)


def _apply(row: Job, job: NormalizedJob, company: str, title: str, digest: str) -> None:
    for name in ("title", "company", "company_logo", "company_url", "description", "location", "countries", "remote_scope", "work_mode", "employment_type",
                 "seniority", "experience_min", "experience_max", "education", "category", "apply_url", "posted_at", "expires_at"):
        value = getattr(job, name)
        if value is not None or name not in ("company_logo", "company_url", "posted_at"):
            setattr(row, name, value)
    if job.salary_min or job.salary_max or row.salary_currency is None:
        _apply_salary(row, job)
    row.company_norm, row.title_norm, row.content_hash = company, title, digest


def _apply_salary(row: Job, job: NormalizedJob) -> None:
    for name in ("salary_min", "salary_max", "salary_currency", "salary_period"):
        setattr(row, name, getattr(job, name))
    row.salary_usd_annual = annual_usd(job.salary_max or job.salary_min, job.salary_currency, job.salary_period)


async def _set_skills(db: AsyncSession, job_id: int, job: NormalizedJob) -> None:
    await db.execute(delete(JobSkill).where(JobSkill.job_id == job_id))
    groups = {"required": job.required_skills, "preferred": job.preferred_skills, "mentioned": job.mentioned_skills}
    chosen: dict[str, str] = {}
    for requirement, skills in groups.items():
        for skill in skills:
            chosen.setdefault(skill, requirement)
    db.add_all(JobSkill(job_id=job_id, skill=s, requirement=r) for s, r in chosen.items())
    await db.flush()


async def lock_companies(db: AsyncSession, companies: list[str]) -> None:
    """Serialise ingestion per company until commit, so two workers cannot both insert the same vacancy.

    Locks are taken in a fixed order to rule out deadlocks.
    """
    for company in sorted({norm_company(c) for c in companies}):
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:c, 42))"), {"c": company})
