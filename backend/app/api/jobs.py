from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, Cursor, Db, Filters, Limit
from app.core.logging import log
from app.core.ratelimit import enforce
from app.models import CompanyContacts, Job, JobApplication, SavedJob
from app.repositories.cursor import Key, fetch
from app.repositories.jobs import best_match, job_fields, list_jobs, match_out
from app.schemas.api import (
    ApplicationIn,
    ApplicationOut,
    ApplicationPatch,
    ApplicationStatus,
    ContactsOut,
    JobDetailOut,
    JobOut,
    JobPage,
    MatchOut,
    Page,
    SortKey,
)
from app.services.contacts.service import claim, contacts_of, contacts_out

router = APIRouter()


@router.get("/jobs", tags=["Jobs"])
async def get_jobs(user: CurrentUser, db: Db, filters: Filters, sort: SortKey = "match", cursor: Cursor = None, limit: Limit = 20, profile_id: int | None = None) -> JobPage:
    """Every job matched by the user's searches, with the best match for each."""
    return await list_jobs(db, user.id, filters, sort, cursor, limit, profile_id=profile_id)


async def _job(db, job_id: int) -> Job:
    job = (await db.execute(select(Job).where(Job.id == job_id).options(selectinload(Job.links), selectinload(Job.skills)))).scalar_one_or_none()
    if job is None:
        raise HTTPException(404, "This job does not exist.")
    return job


@router.get("/jobs/{job_id}", tags=["Jobs"])
async def get_job(job_id: int, user: CurrentUser, db: Db, profile_id: int | None = None) -> JobDetailOut:
    job = await _job(db, job_id)
    match = await best_match(db, user.id, job_id, profile_id)
    saved = await db.get(SavedJob, (user.id, job_id))
    status = (await db.execute(select(JobApplication.status).where(JobApplication.user_id == user.id, JobApplication.job_id == job_id))).scalar_one_or_none()
    skills = {level: sorted(s.skill for s in job.skills if s.requirement == level) for level in ("required", "preferred", "mentioned")}
    contacts = (await contacts_of(db, [job])).get(job.company_norm)
    return JobDetailOut(**job_fields(job, contacts), match=match_out(match) if match else None, is_saved=saved is not None, application_status=status,
                        description=job.description, company_url=job.company_url, category=job.category, education=job.education,
                        required_skills=skills["required"], preferred_skills=skills["preferred"], mentioned_skills=skills["mentioned"])


@router.get("/jobs/{job_id}/match", tags=["Jobs"])
async def get_match(job_id: int, user: CurrentUser, db: Db, profile_id: int | None = None) -> MatchOut:
    match = await best_match(db, user.id, job_id, profile_id)
    if match is None:
        raise HTTPException(404, "This job has not been compared with your profiles.")
    return match_out(match)


async def enqueue_contacts(companies: list[str]) -> None:
    from app.workers.tasks import find_contacts
    await run_in_threadpool(find_contacts.apply_async, args=(companies,), retry=False)


@router.post("/jobs/{job_id}/contacts", status_code=202, tags=["Jobs"])
async def look_up_contacts(job_id: int, user: CurrentUser, db: Db) -> ContactsOut:
    """Look for the HR contacts that the job's company publishes. Poll the job until contacts.status is no longer `searching`."""
    job = await _job(db, job_id)
    claimed = await claim(db, {job.company_norm: job.company}, again=True)
    if claimed:
        await enforce(f"contacts:{user.id}", 60, 3600)
        await db.commit()  # the worker must be able to see the row
        try:
            await enqueue_contacts(claimed)
        except Exception as exc:
            log.error("enqueue_failed", error=type(exc).__name__)
            await db.execute(delete(CompanyContacts).where(CompanyContacts.company_norm == job.company_norm))
            await db.commit()
            raise HTTPException(503, "The lookup could not be started because the job queue is not reachable. Please try again shortly.") from exc
    row = (await db.execute(select(CompanyContacts).where(CompanyContacts.company_norm == job.company_norm).execution_options(populate_existing=True))).scalar_one()
    return ContactsOut(**contacts_out(job, row))


@router.post("/jobs/{job_id}/save", status_code=204, tags=["Saved jobs"])
async def save_job(job_id: int, user: CurrentUser, db: Db) -> None:
    await _job(db, job_id)
    await db.execute(insert(SavedJob).values(user_id=user.id, job_id=job_id).on_conflict_do_nothing())


@router.delete("/jobs/{job_id}/save", status_code=204, tags=["Saved jobs"])
async def unsave_job(job_id: int, user: CurrentUser, db: Db) -> None:
    await db.execute(delete(SavedJob).where(SavedJob.user_id == user.id, SavedJob.job_id == job_id))


async def _application_out(db, application: JobApplication, saved: set[int]) -> ApplicationOut:
    job = application.job
    match = await best_match(db, application.user_id, job.id)
    names = ("id", "status", "notes", "applied_on", "interview_at", "created_at", "updated_at")
    return ApplicationOut(**{n: getattr(application, n) for n in names}, job=JobOut(
        **job_fields(job, (await contacts_of(db, [job])).get(job.company_norm)), match=match_out(match) if match else None, is_saved=job.id in saved, application_status=application.status))


def _applications(user_id: int):
    return select(JobApplication).where(JobApplication.user_id == user_id).options(selectinload(JobApplication.job).selectinload(Job.links))


async def _saved(db, user_id: int) -> set[int]:
    return set((await db.execute(select(SavedJob.job_id).where(SavedJob.user_id == user_id))).scalars())


@router.post("/applications", status_code=201, tags=["Applications"])
async def track_application(body: ApplicationIn, user: CurrentUser, db: Db) -> ApplicationOut:
    """Track a job. This never submits an application; it only records what the user did."""
    await _job(db, body.job_id)
    created = (await db.execute(insert(JobApplication).values(user_id=user.id, **body.model_dump()).on_conflict_do_nothing(
        index_elements=["user_id", "job_id"]).returning(JobApplication.id))).scalar_one_or_none()
    if created is None:
        raise HTTPException(409, "You are already tracking this job.")
    row = (await db.execute(_applications(user.id).where(JobApplication.id == created))).scalar_one()
    return await _application_out(db, row, await _saved(db, user.id))


@router.get("/applications", tags=["Applications"])
async def list_applications(user: CurrentUser, db: Db, status: ApplicationStatus | None = None, job_id: int | None = None, cursor: Cursor = None, limit: Limit = 20) -> Page[ApplicationOut]:
    """The most recently changed first."""
    query = _applications(user.id)
    if status:
        query = query.where(JobApplication.status == status)
    if job_id is not None:
        query = query.where(JobApplication.job_id == job_id)
    total = (await db.execute(select(func.count()).select_from(query.with_only_columns(JobApplication.id).subquery()))).scalar_one()
    rows, next_cursor = await fetch(db, query, "applications", [Key(JobApplication.updated_at), Key(JobApplication.id)], cursor, limit)
    saved = await _saved(db, user.id)
    return Page(items=[await _application_out(db, r[0], saved) for r in rows], total=total, next_cursor=next_cursor)


async def _own_application(db, user_id: int, application_id: int) -> JobApplication:
    row = (await db.execute(_applications(user_id).where(JobApplication.id == application_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "This application does not exist.")
    return row


@router.patch("/applications/{application_id}", tags=["Applications"])
async def update_application(application_id: int, body: ApplicationPatch, user: CurrentUser, db: Db) -> ApplicationOut:
    row = await _own_application(db, user.id, application_id)
    for name, value in body.model_dump(exclude_unset=True).items():
        if value is not None or name in ("applied_on", "interview_at"):  # dates can be cleared
            setattr(row, name, value)
    await db.flush()
    await db.refresh(row, ["updated_at"])
    return await _application_out(db, row, await _saved(db, user.id))


@router.delete("/applications/{application_id}", status_code=204, tags=["Applications"])
async def delete_application(application_id: int, user: CurrentUser, db: Db) -> None:
    await db.delete(await _own_application(db, user.id, application_id))
