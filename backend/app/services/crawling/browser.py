"""A headless browser for pages that only show their jobs after running JavaScript.

The browser has no network access of its own. Every request is made by the app through SafeTransport, so redirects, DNS tricks
and scripts on a page someone else chose cannot reach internal addresses.

Needs `pip install -r requirements-browser.txt && playwright install chromium`, or an installed Chrome.
"""
import asyncio
import contextlib
import re
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.crawling.safety import SafeTransport, UnsafeUrlError

# Every host name fails to resolve inside the browser, and WebRTC may not open sockets either.
ARGS = ["--host-resolver-rules=MAP * ~NOTFOUND", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]
_SKIP_TYPES = ("image", "media", "font", "ping")
# Visits by a crawler should not count in a company's analytics or advertising.
_TRACKERS = re.compile(r"(^|\.)(google-analytics|analytics\.google|googletagmanager|doubleclick|googleadservices|facebook|hotjar|clarity|segment|linkedin)\.(com|net|io|ms)$")
_HOP_HEADERS = {"content-encoding", "content-length", "transfer-encoding", "connection", "keep-alive", "alt-svc"}
_SETTLE_SECONDS = 10


class BrowserUnavailable(Exception):
    pass


@dataclass
class Rendered:
    url: str
    html: str
    requested: list[str]  # addresses the page asked for: job lists are often loaded from another site


class Browser:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._client = httpx.AsyncClient(
            transport=transport or SafeTransport(), timeout=settings.crawl_request_timeout, follow_redirects=True, max_redirects=5,
            event_hooks={"request": [Fetcher._check_request]})
        self._playwright = self._browser = None

    async def __aenter__(self) -> "Browser":
        try:
            from playwright.async_api import Error, async_playwright
        except ImportError as exc:
            await self._client.aclose()
            raise BrowserUnavailable from exc
        self._playwright = await async_playwright().start()
        for channel in (None, "chrome"):  # Playwright's own Chromium, or else a Chrome that is already installed
            with contextlib.suppress(Error):
                self._browser = await self._playwright.chromium.launch(channel=channel, args=ARGS)
                return self
        await self.__aexit__()
        raise BrowserUnavailable

    async def __aexit__(self, *_) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        await self._client.aclose()

    async def open(self, url: str) -> Rendered:
        from playwright.async_api import Error, TimeoutError
        requested: list[str] = []
        context = await self._browser.new_context(user_agent=self.settings.crawler_user_agent, service_workers="block")

        async def handle(route) -> None:
            requested.append(route.request.url)
            with contextlib.suppress(Error):  # the page may already be closed
                await self._answer(route)

        try:
            await context.route("**/*", handle)
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=self.settings.crawl_request_timeout * 1000)
            with contextlib.suppress(TimeoutError):  # some pages never stop loading; read what is there
                await page.wait_for_load_state("networkidle", timeout=_SETTLE_SECONDS * 1000)
            return Rendered(page.url, await page.content(), requested)
        except Error as exc:
            raise FetchError(f"{httpx.URL(url).host} could not be opened in the browser") from exc
        finally:
            await context.close()

    async def _answer(self, route) -> None:
        request = route.request
        if request.resource_type in _SKIP_TYPES or _TRACKERS.search(httpx.URL(request.url).host):
            return await route.abort()
        headers = {k: v for k, v in request.headers.items() if k not in ("host", "accept-encoding", "content-length")}
        limit = self.settings.crawl_max_response_mb * 1024 * 1024
        try:
            async with asyncio.timeout(self.settings.crawl_request_timeout), self._client.stream(
                    request.method, request.url, headers=headers, content=request.post_data_buffer) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > limit:
                        return await route.abort()
                kept = {k: v for k, v in response.headers.items() if k.lower() not in _HOP_HEADERS}
        except (httpx.HTTPError, httpx.InvalidURL, UnsafeUrlError, TimeoutError):
            return await route.abort()
        await route.fulfill(status=response.status_code, headers=kept, body=bytes(body))
