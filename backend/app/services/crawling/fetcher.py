"""The only way source adapters reach the network: SSRF-safe, rate limited, cached and retried."""
import asyncio
import json
import random
import time
import zlib
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from protego import Protego
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.logging import log
from app.core.redis import get_redis
from app.services.crawling.safety import SafeTransport, UnsafeUrlError, validate_url
from app.utils.text import stable_hash

RETRY_STATUS = {429, 500, 502, 503, 504}
_MAX_WAIT = 30.0
# Reserves the next free slot for a host. Shared by all workers, so limits hold across processes.
_SLOT_LUA = """
local t = redis.call('TIME'); local now = t[1] * 1000 + math.floor(t[2] / 1000)
local nxt = tonumber(redis.call('GET', KEYS[1]) or '0')
if nxt < now then nxt = now end
redis.call('SET', KEYS[1], nxt + tonumber(ARGV[1]), 'PX', tonumber(ARGV[1]) + 120000)
return nxt - now
"""


class FetchError(Exception):
    """A failure that is safe to show to users: it never contains query strings or credentials."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Fetched:
    status: int
    body: bytes
    url: str
    from_cache: bool = False

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        try:
            return json.loads(self.body)
        except ValueError as exc:
            raise FetchError(f"{urlsplit(self.url).hostname} returned something that is not JSON") from exc


class Fetcher:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client or httpx.AsyncClient(
            transport=SafeTransport(), timeout=settings.crawl_request_timeout, follow_redirects=True, max_redirects=5,
            headers={"User-Agent": settings.crawler_user_agent, "Accept-Encoding": "gzip, deflate"},
            event_hooks={"request": [self._check_request]},
        )
        self._locks: dict[str, asyncio.Lock] = {}
        self._robots: dict[str, Protego | None] = {}

    @staticmethod
    async def _check_request(request: httpx.Request) -> None:
        validate_url(str(request.url))  # also runs for every redirect hop

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(self, url: str, **kwargs) -> Fetched:
        return await self.request("GET", url, **kwargs)

    async def request(self, method: str, url: str, *, params: dict | None = None, json_body: dict | None = None,
                      headers: dict | None = None, cache_ttl: int = 0, min_interval: float = 1.0) -> Fetched:
        """Fetch a URL. With cache_ttl, a fresh copy is reused and a stale one is revalidated (ETag / Last-Modified)."""
        validate_url(url)
        key = "http:" + stable_hash([method, url, params, json_body])
        async with self._locks.setdefault(key, asyncio.Lock()):
            cached = await self._load(key) if cache_ttl else None
            if cached and time.time() - float(cached[b"at"]) < cache_ttl:
                return Fetched(200, zlib.decompress(cached[b"body"]), url, from_cache=True)
            send = dict(headers or {})
            if cached and cached.get(b"etag"):
                send["If-None-Match"] = cached[b"etag"].decode()
            if cached and cached.get(b"modified"):
                send["If-Modified-Since"] = cached[b"modified"].decode()
            response, body = await self._send(method, url, params, json_body, send, min_interval)
            if response.status_code == 304 and cached:
                body = zlib.decompress(cached[b"body"])
                await self._store(key, body, cached.get(b"etag", b""), cached.get(b"modified", b""), cache_ttl)
                return Fetched(200, body, url, from_cache=True)
            if response.status_code >= 400:
                raise FetchError(_describe(url, response.status_code), response.status_code)
            if cache_ttl:
                await self._store(key, body, response.headers.get("etag", "").encode(),
                                  response.headers.get("last-modified", "").encode(), cache_ttl)
            return Fetched(response.status_code, body, str(response.url))

    async def _send(self, method, url, params, json_body, headers, min_interval) -> tuple[httpx.Response, bytes]:
        host = urlsplit(url).hostname or ""
        limit = self.settings.crawl_max_response_mb * 1024 * 1024
        for attempt in range(self.settings.crawl_max_retries + 1):
            last_try = attempt == self.settings.crawl_max_retries
            await self._wait_turn(host, min_interval)
            try:
                async with self._client.stream(method, url, params=params, json=json_body, headers=headers) as response:
                    if response.status_code in RETRY_STATUS and not last_try:
                        await asyncio.sleep(_backoff(attempt, response.headers.get("retry-after")))
                        continue
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > limit:
                            raise FetchError(f"{host} sent more than {self.settings.crawl_max_response_mb} MB")
                        chunks.append(chunk)
                    return response, b"".join(chunks)
            except UnsafeUrlError as exc:
                raise FetchError(f"Blocked by the crawler's safety rules: {exc}") from exc
            except httpx.TooManyRedirects as exc:
                raise FetchError(f"{host} redirected too many times") from exc
            except httpx.TransportError as exc:
                if last_try:
                    kind = "timed out" if isinstance(exc, httpx.TimeoutException) else "could not be reached"
                    raise FetchError(f"{host} {kind}") from exc
                await asyncio.sleep(_backoff(attempt, None))
        raise FetchError(f"{host} could not be reached")  # pragma: no cover

    async def _wait_turn(self, host: str, min_interval: float) -> None:
        if min_interval <= 0:
            return
        try:
            wait_ms = await get_redis().eval(_SLOT_LUA, 1, f"slot:{host}", int(min_interval * 1000))
        except (RedisError, OSError):
            wait_ms = min_interval * 1000  # without shared state, always pause between requests
        if wait_ms:
            await asyncio.sleep(float(wait_ms) / 1000)

    async def _load(self, key: str) -> dict | None:
        try:
            return await get_redis().hgetall(key) or None
        except (RedisError, OSError):
            return None

    async def _store(self, key: str, body: bytes, etag: bytes, modified: bytes, ttl: int) -> None:
        try:
            redis = get_redis()
            await redis.hset(key, mapping={"at": time.time(), "etag": etag, "modified": modified, "body": zlib.compress(body)})
            # Kept past its freshness only when it can be revalidated cheaply.
            await redis.expire(key, max(ttl, 86400) if etag or modified else ttl)
        except (RedisError, OSError) as exc:
            log.warning("http_cache_unavailable", error=str(exc))

    async def robots_allowed(self, url: str) -> bool:
        """robots.txt check for ordinary web pages. Unreachable robots.txt means do not crawl."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            try:
                fetched = await self.get(origin + "/robots.txt", cache_ttl=86400)
                self._robots[origin] = Protego.parse(fetched.text)
            except FetchError as exc:
                missing = exc.status is not None and 400 <= exc.status < 500 and exc.status not in (401, 403, 429)
                self._robots[origin] = Protego.parse("") if missing else None
        rules = self._robots[origin]
        return rules is not None and rules.can_fetch(url, self.settings.crawler_user_agent)


def _backoff(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        try:
            return min(float(retry_after), _MAX_WAIT)
        except ValueError:
            try:
                return min(max(parsedate_to_datetime(retry_after).timestamp() - time.time(), 0), _MAX_WAIT)
            except (TypeError, ValueError):
                pass
    return min(2**attempt + random.random(), _MAX_WAIT)


def _describe(url: str, status: int) -> str:
    host = urlsplit(url).hostname
    reason = {401: "rejected the API credentials", 403: "refused access", 404: "has no such page or board",
              410: "says this page is gone", 429: "is rate limiting requests"}.get(status, f"answered with HTTP {status}")
    return f"{host} {reason}"
