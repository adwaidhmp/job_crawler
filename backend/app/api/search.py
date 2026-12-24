import asyncio
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, Cursor, Db, Filters, Limit, own_profile, session_user
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.logging import log
from app.core.ratelimit import enforce
from app.core.redis import get_redis
from app.models import CrawlSession, JobSearchProfile
from app.repositories.jobs import list_jobs
from app.repositories.searches import search_out
from app.schemas.api import JobPage, PageCrawlIn, SearchOut, SearchStartIn, SortKey
from app.services.discovery.engine import TERMINAL
from app.services.discovery.sessions import PAGE, active_page_session, active_session, create_session

router = APIRouter(prefix="/search", tags=["Search"])


async def enqueue(session_id: int) -> None:
    from app.workers.tasks import run_search
    await run_in_threadpool(run_search.apply_async, args=(session_id,), retry=False)


@router.post("/start", status_code=202)
async def start_search(body: SearchStartIn, user: CurrentUser, db: Db) -> SearchOut:
    """Start a search. If the same search is already running, that one is returned."""
    if body.criteria is None and body.profile_id is None:
        raise HTTPException(422, "Send profile_id or criteria.")
    user_id = user.id
    await db.execute(text("SELECT pg_advisory_xact_lock(7, :u)"), {"u": user_id})  # a double click must not start two searches
    if body.profile_id is not None:
        profile = await own_profile(db, user, body.profile_id)
    else:
        profile = (await db.execute(select(JobSearchProfile).where(
            JobSearchProfile.user_id == user_id, JobSearchProfile.criteria_hash == body.criteria.hash,
        ).order_by(JobSearchProfile.is_saved.desc(), JobSearchProfile.id).limit(1))).scalar_one_or_none()
        if profile is None:
            profile = JobSearchProfile(user_id=user_id, name=body.criteria.role, is_saved=False, **body.criteria.profile_columns())
            db.add(profile)
            await db.flush()
    session = await active_session(db, profile.id)
    if session is None:
        session = await _launch(db, profile, "manual")
    return await search_out(db, session.id, user_id)


async def _launch(db: AsyncSession, profile: JobSearchProfile, trigger: str, page_url: str | None = None) -> CrawlSession:
    await enforce(f"search:{profile.user_id}", get_settings().rate_limit_search_per_hour, 3600)
    session = await create_session(db, profile, trigger, page_url)
    await db.commit()  # the worker must be able to see the session
    try:
        await enqueue(session.id)
    except Exception as exc:
        log.error("enqueue_failed", session_id=session.id, error=type(exc).__name__)
        session.status, session.error = "failed", "The background worker queue is not reachable."
        await db.commit()
        raise HTTPException(503, "The search could not be started because the job queue is not reachable. Please try again shortly.") from exc
    return session


@router.post("/page", status_code=202)
async def crawl_page(body: PageCrawlIn, user: CurrentUser, db: Db) -> SearchOut:
    """Read one careers page and the job pages it links to. The jobs are scored against the user's latest search."""
    user_id = user.id
    await db.execute(text("SELECT pg_advisory_xact_lock(7, :u)"), {"u": user_id})
    session = await active_page_session(db, user_id, body.url)
    if session is None:
        profile = (await db.execute(select(JobSearchProfile).outerjoin(
            CrawlSession, (CrawlSession.profile_id == JobSearchProfile.id) & (CrawlSession.trigger != PAGE),
        ).where(JobSearchProfile.user_id == user_id).order_by(CrawlSession.id.desc().nulls_last(), JobSearchProfile.id.desc()).limit(1))).scalar_one_or_none()
        if profile is None:
            raise HTTPException(409, "Search for a job role first. Jobs from a careers page are scored against your latest search.")
        session = await _launch(db, profile, PAGE, body.url)
    return await search_out(db, session.id, user_id)


@router.get("")
async def recent_searches(user: CurrentUser, db: Db, limit: Limit = 10, kind: Literal["search", "page"] = "search") -> list[SearchOut]:
    """The latest searches, or with kind=page the latest careers pages."""
    ids = (await db.execute(select(CrawlSession.id).where(CrawlSession.user_id == user.id, (CrawlSession.trigger == PAGE) == (kind == "page")).order_by(CrawlSession.id.desc()).limit(limit))).scalars().all()
    return [await search_out(db, i, user.id) for i in ids]


@router.get("/{search_id}")
async def get_search(search_id: int, user: CurrentUser, db: Db) -> SearchOut:
    result = await search_out(db, search_id, user.id)
    if result is None:
        raise HTTPException(404, "This search does not exist.")
    return result


@router.get("/{search_id}/progress", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {}}}})
async def search_progress(search_id: int, request: Request) -> StreamingResponse:
    """Server-sent events. Each `progress` event is a full snapshot (same shape as GET /search/{id}); `done` ends the stream.

    Database sessions are opened per snapshot, so an open stream does not hold a connection.
    """
    async with session_scope() as db:
        user_id = (await session_user(request, db)).id
        if await search_out(db, search_id, user_id) is None:
            raise HTTPException(404, "This search does not exist.")

    async def stream() -> AsyncIterator[str]:
        pubsub = get_redis().pubsub(ignore_subscribe_messages=True)
        try:
            await pubsub.subscribe(f"progress:{search_id}")
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                async with session_scope() as db:
                    snapshot = await search_out(db, search_id, user_id)
                if snapshot is None:
                    return
                yield f"event: progress\ndata: {snapshot.model_dump_json()}\n\n"
                if snapshot.status in TERMINAL:
                    yield "event: done\ndata: {}\n\n"
                    return
                # Wake up on a change, or after 10 seconds in case a message was missed.
                await pubsub.get_message(timeout=10)
                await asyncio.sleep(0.4)
                while await pubsub.get_message(timeout=0) is not None:  # merge bursts into one snapshot
                    pass
        finally:
            await pubsub.aclose()

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{search_id}/results")
async def search_results(search_id: int, user: CurrentUser, db: Db, filters: Filters, sort: SortKey = "match", cursor: Cursor = None, limit: Limit = 20) -> JobPage:
    """Jobs found by this search. Available while the search is still running."""
    session = await db.get(CrawlSession, search_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(404, "This search does not exist.")
    return await list_jobs(db, user.id, filters, sort, cursor, limit, session_id=search_id, profile_id=session.profile_id)
