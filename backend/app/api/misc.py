from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response
from redis.exceptions import RedisError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import CurrentUser, Cursor, Db, Limit
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.redis import get_redis
from app.models import JobSource, Notification
from app.repositories.cursor import Key, fetch
from app.schemas.api import NotificationOut, NotificationPage, SkillGroupOut, SourceOut
from app.sources.base import all_sources
from app.utils.taxonomy import skill_catalog

router = APIRouter()


@router.get("/notifications", tags=["Notifications"])
async def list_notifications(user: CurrentUser, db: Db, cursor: Cursor = None, limit: Limit = 20) -> NotificationPage:
    mine = Notification.user_id == user.id
    total, unread = (await db.execute(select(func.count(), func.count().filter(Notification.read_at.is_(None))).where(mine))).one()
    rows, next_cursor = await fetch(db, select(Notification).where(mine), "notifications", [Key(Notification.created_at), Key(Notification.id)], cursor, limit)
    return NotificationPage(items=[NotificationOut.model_validate(r[0]) for r in rows], total=total, unread=unread, next_cursor=next_cursor)


@router.post("/notifications/read-all", status_code=204, tags=["Notifications"])
async def read_all(user: CurrentUser, db: Db) -> None:
    await db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None)).values(read_at=datetime.now(UTC)))


@router.post("/notifications/{notification_id}/read", status_code=204, tags=["Notifications"])
async def read_one(notification_id: int, user: CurrentUser, db: Db) -> None:
    result = await db.execute(update(Notification).where(Notification.id == notification_id, Notification.user_id == user.id)
                              .values(read_at=func.coalesce(Notification.read_at, datetime.now(UTC))))
    if not result.rowcount:
        raise HTTPException(404, "This notification does not exist.")


@router.get("/sources", tags=["Sources"])
async def list_sources(user: CurrentUser, db: Db) -> list[SourceOut]:
    """Every job source, whether it can be used right now, and how its last run went."""
    rows = {r.key: r for r in (await db.execute(select(JobSource))).scalars()}
    result = []
    for key, cls in all_sources().items():
        status, row = cls(None, get_settings()).get_source_status(), rows.get(key)
        health = {n: getattr(row, n) if row else default for n, default in (("last_success_at", None), ("last_failure_at", None), ("last_error", None), ("consecutive_failures", 0))}
        info = cls.info
        result.append(SourceOut(key=key, name=info.name, homepage=info.homepage, kind=info.kind, access_notes=info.access_notes, available=status.available,
                                reason=status.reason, credentials=list(info.credentials), **health))
    return result


@router.get("/skills", tags=["Search"])
async def skills(user: CurrentUser) -> list[SkillGroupOut]:
    """Skills to choose from in the search form. Searches also accept skills that are not listed."""
    return [SkillGroupOut.model_validate(group) for group in skill_catalog()]


@router.get("/config", tags=["System"])
async def public_config(user: CurrentUser) -> dict:
    """Settings the interface needs. Contains no secrets."""
    s = get_settings()
    return {"ai_enabled": s.ai_configured, "ai_model": s.openai_model if s.ai_configured else None, "ai_max_jobs_per_search": s.ai_max_jobs_per_search,
            "weights": s.weights, "relevant_threshold": s.relevant_match_threshold, "high_threshold": s.high_match_threshold}


@router.get("/health", tags=["System"])
async def health(response: Response) -> dict:
    checks = {"database": False, "redis": False}
    try:
        async with session_scope() as db:
            await db.execute(text("SELECT 1"))
        checks["database"] = True
    except (SQLAlchemyError, OSError):
        pass
    try:
        checks["redis"] = bool(await get_redis().ping())
    except (RedisError, OSError):
        pass
    ok = all(checks.values())
    response.status_code = 200 if ok else 503
    return {"status": "ok" if ok else "degraded", **checks}
