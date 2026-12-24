from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, Db, own_profile
from app.core.config import get_settings
from app.models import CrawlSession, JobMatchResult, JobSearchProfile, ScheduledSearch
from app.schemas.api import MonitoringIn, MonitoringPatch, ProfileIn, ProfileOut, ProfilePatch, ScheduleOut
from app.schemas.search import SearchCriteria
from app.services.discovery.sessions import PAGE
from app.services.matching.service import match_with_rules

router = APIRouter(tags=["Search profiles"])
MAX_PROFILES = 50


async def profile_out(db, profile: JobSearchProfile) -> ProfileOut:
    schedule = (await db.execute(select(ScheduledSearch).where(ScheduledSearch.profile_id == profile.id))).scalar_one_or_none()
    last = (await db.execute(select(func.max(CrawlSession.id)).where(CrawlSession.profile_id == profile.id, CrawlSession.trigger != PAGE))).scalar()
    return ProfileOut(id=profile.id, name=profile.name, criteria=SearchCriteria.from_profile(profile), schedule=ScheduleOut.model_validate(schedule) if schedule else None,
                      last_search_id=last, created_at=profile.created_at, updated_at=profile.updated_at)


@router.post("/profiles", status_code=201)
async def create_profile(body: ProfileIn, user: CurrentUser, db: Db) -> ProfileOut:
    count = (await db.execute(select(func.count()).select_from(JobSearchProfile).where(JobSearchProfile.user_id == user.id, JobSearchProfile.is_saved))).scalar_one()
    if count >= MAX_PROFILES:
        raise HTTPException(409, f"You can save up to {MAX_PROFILES} search profiles.")
    criteria = SearchCriteria.model_validate(body.model_dump(exclude={"name"}))
    # Saving a search that was already run as a one-off keeps its results.
    profile = (await db.execute(select(JobSearchProfile).where(JobSearchProfile.user_id == user.id, JobSearchProfile.is_saved.is_(False),
                                                               JobSearchProfile.criteria_hash == criteria.hash).limit(1))).scalar_one_or_none()
    if profile:
        profile.name, profile.is_saved = body.name, True
    else:
        profile = JobSearchProfile(user_id=user.id, name=body.name, is_saved=True, **criteria.profile_columns())
        db.add(profile)
    await db.flush()
    await db.refresh(profile)
    return await profile_out(db, profile)


@router.get("/profiles")
async def list_profiles(user: CurrentUser, db: Db) -> list[ProfileOut]:
    rows = (await db.execute(select(JobSearchProfile).where(JobSearchProfile.user_id == user.id, JobSearchProfile.is_saved)
                             .options(selectinload(JobSearchProfile.schedule)).order_by(JobSearchProfile.updated_at.desc()))).scalars().all()
    return [await profile_out(db, p) for p in rows]


@router.patch("/profiles/{profile_id}")
async def update_profile(profile_id: int, body: ProfilePatch, user: CurrentUser, db: Db) -> ProfileOut:
    profile = await own_profile(db, user, profile_id)
    changes = dict(body.model_extra or {})
    unknown = set(changes) - set(SearchCriteria.model_fields)
    if unknown:
        raise HTTPException(422, f"Unknown fields: {', '.join(sorted(unknown))}")
    try:
        criteria = SearchCriteria.model_validate(SearchCriteria.from_profile(profile).model_dump() | changes)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    if body.name:
        profile.name = body.name
    if criteria.hash != profile.criteria_hash:
        for column, value in criteria.profile_columns().items():
            setattr(profile, column, value)
        await db.flush()
        job_ids = list((await db.execute(select(JobMatchResult.job_id).where(JobMatchResult.profile_id == profile.id))).scalars())
        await match_with_rules(db, profile.id, criteria, job_ids, get_settings())  # AI refines them on the next search
    await db.flush()
    await db.refresh(profile)
    return await profile_out(db, profile)


@router.delete("/profiles/{profile_id}", status_code=204)
async def delete_profile(profile_id: int, user: CurrentUser, db: Db) -> None:
    """Also deletes the profile's schedule, search history and match results. Jobs, saved jobs and applications stay."""
    await db.delete(await own_profile(db, user, profile_id))


async def _schedule(db, profile_id: int) -> ScheduledSearch | None:
    return (await db.execute(select(ScheduledSearch).where(ScheduledSearch.profile_id == profile_id))).scalar_one_or_none()


@router.post("/monitoring/enable", tags=["Monitoring"])
async def enable_monitoring(body: MonitoringIn, user: CurrentUser, db: Db) -> ScheduleOut:
    """Start automatic searches. The first one runs within a minute."""
    profile = await own_profile(db, user, body.profile_id)
    if not profile.is_saved:
        raise HTTPException(409, "Save this search as a profile before turning on automatic searches.")
    schedule = await _schedule(db, profile.id)
    if schedule is None:
        schedule = ScheduledSearch(profile_id=profile.id)
        db.add(schedule)
    schedule.interval_hours, schedule.enabled, schedule.next_run_at = body.interval_hours, True, datetime.now(UTC)
    await db.flush()
    return ScheduleOut.model_validate(schedule)


@router.patch("/monitoring/{profile_id}", tags=["Monitoring"])
async def update_monitoring(profile_id: int, body: MonitoringPatch, user: CurrentUser, db: Db) -> ScheduleOut:
    schedule = await _schedule(db, (await own_profile(db, user, profile_id)).id)
    if schedule is None:
        raise HTTPException(404, "Automatic searches are not set up for this profile.")
    if body.interval_hours is not None:
        schedule.interval_hours = body.interval_hours
        schedule.next_run_at = (schedule.last_run_at or datetime.now(UTC)) + timedelta(hours=body.interval_hours)
    if body.enabled is not None:
        schedule.enabled = body.enabled
    await db.flush()
    return ScheduleOut.model_validate(schedule)


@router.delete("/monitoring/{profile_id}", status_code=204, tags=["Monitoring"])
async def disable_monitoring(profile_id: int, user: CurrentUser, db: Db) -> None:
    schedule = await _schedule(db, (await own_profile(db, user, profile_id)).id)
    if schedule is not None:
        await db.delete(schedule)
