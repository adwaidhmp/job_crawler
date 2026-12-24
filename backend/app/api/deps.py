from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.ratelimit import client_ip, enforce
from app.core.security import COOKIE_NAME, decode_token, password_mark
from app.models import JobSearchProfile, User
from app.repositories.jobs import JobFilters
from app.schemas.search import EmploymentType, WorkMode

Db = Annotated[AsyncSession, Depends(get_db)]
UNAUTHENTICATED = HTTPException(401, "Please sign in.", headers={"WWW-Authenticate": "Bearer"})


async def session_user(request: Request, db: AsyncSession) -> User:
    """The signed-in user. Raises 401 when nobody is, or when the password has changed since they signed in."""
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE_NAME)
    session = decode_token(token) if token else None
    if session is None:
        raise UNAUTHENTICATED
    user_id, mark = session
    user = await db.get(User, user_id)
    if user is None or not user.is_active or (mark is not None and mark != password_mark(user.password_hash)):
        raise UNAUTHENTICATED
    return user


async def current_user(request: Request, db: Db) -> User:
    user = await session_user(request, db)
    await enforce(f"api:{user.id}", get_settings().rate_limit_api_per_minute, 60)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def limit_auth(request: Request) -> None:
    await enforce(f"auth:{client_ip(request)}", get_settings().rate_limit_auth_per_minute, 60)


async def own_profile(db: AsyncSession, user: User, profile_id: int) -> JobSearchProfile:
    profile = await db.get(JobSearchProfile, profile_id)
    if profile is None or profile.user_id != user.id:
        raise HTTPException(404, "This search profile does not exist.")
    return profile


def job_filters(
    q: Annotated[str | None, Query(max_length=100)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    max_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    max_experience: Annotated[float | None, Query(ge=0, le=50)] = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    work_mode: Annotated[list[WorkMode | Literal["unknown"]] | None, Query()] = None,
    employment_type: Annotated[list[EmploymentType] | None, Query()] = None,
    company: Annotated[str | None, Query(max_length=100)] = None,
    source: Annotated[list[str] | None, Query()] = None,
    min_salary_usd: Annotated[float | None, Query(ge=0, description="Approximate yearly salary in US dollars")] = None,
    posted_within_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    new_only: bool = False, saved_only: bool = False, include_expired: bool = False, include_dismissed: bool = False,
) -> JobFilters:
    return JobFilters(q, min_score, max_score, max_experience, location, work_mode, employment_type, company, source, min_salary_usd, posted_within_days,
                      new_only, saved_only, include_expired, include_dismissed)


Filters = Annotated[JobFilters, Depends(job_filters)]
Cursor = Annotated[str | None, Query(max_length=2000, description="next_cursor of the previous response. Leave out to start at the beginning")]
Limit = Annotated[int, Query(ge=1, le=100)]
