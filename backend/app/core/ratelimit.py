import time

from fastapi import HTTPException, Request
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.logging import log
from app.core.redis import get_redis


def client_ip(request: Request) -> str:
    """The peer address, or the entry our own trusted proxies appended to X-Forwarded-For."""
    trusted = get_settings().trusted_proxy_count
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if trusted and len(hops) >= trusted:
        return hops[-trusted]
    return request.client.host if request.client else "unknown"


async def enforce(bucket: str, limit: int, window_seconds: int) -> None:
    """Fixed-window limiter. If Redis is down the request is allowed and the outage is logged."""
    slot = int(time.time()) // window_seconds
    key = f"rl:{bucket}:{slot}"
    try:
        redis = get_redis()
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, window_seconds)
    except (RedisError, OSError) as exc:
        log.warning("rate_limit_unavailable", error=str(exc))
        return
    if count > limit:
        retry = window_seconds - int(time.time()) % window_seconds
        raise HTTPException(429, "Too many requests. Please wait and try again.", headers={"Retry-After": str(retry)})
