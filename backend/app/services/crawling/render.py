"""Optional Playwright rendering for configured career pages that build their job list with JavaScript.

Needs `pip install -r requirements-browser.txt && playwright install chromium` and CAREER_PAGE_RENDER_JS=true.
"""
import contextlib
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

from app.core.config import Settings
from app.services.crawling.fetcher import Fetcher
from app.services.crawling.safety import UnsafeUrlError, resolve_public, validate_url


async def guard_route(route) -> None:
    """Checks every request the page makes, not only the first one."""
    url = route.request.url
    try:
        if route.request.resource_type in ("image", "media", "font"):
            return await route.abort()
        validate_url(url)
        parts = urlsplit(url)
        await resolve_public(parts.hostname, 443 if parts.scheme == "https" else 80)
    except (UnsafeUrlError, OSError):
        return await route.abort()
    except Exception:  # an unresolvable host must abort the request, not hang the page
        return await route.abort()
    await route.continue_()


async def render_seeds(seeds: list[str], settings: Settings) -> AsyncIterator[dict]:
    from app.sources.web_pages import job_postings
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright
    except ImportError:
        yield {"warning": "JavaScript rendering is on, but Playwright is not installed"}
        return
    fetcher = Fetcher(settings)
    try:
        async with async_playwright() as playwright:
            browser = None
            for channel in (None, "chrome"):  # Playwright's own Chromium, or else a Chrome that is already installed
                with contextlib.suppress(PlaywrightError):
                    browser = await playwright.chromium.launch(channel=channel)
                    break
            if browser is None:
                yield {"warning": "JavaScript rendering is on, but no Chromium browser is installed"}
                return
            context = await browser.new_context(user_agent=settings.crawler_user_agent, service_workers="block")
            await context.route("**/*", guard_route)
            for url in seeds:
                host = urlsplit(url).hostname
                if not await fetcher.robots_allowed(url):
                    yield {"warning": f"{host}: robots.txt disallows this page"}
                    continue
                page = await context.new_page()
                try:
                    await page.goto(url, wait_until="networkidle", timeout=settings.crawl_request_timeout * 1000)
                    for posting in job_postings(await page.content()):
                        yield {"posting": posting, "page_url": page.url}
                    links = await page.eval_on_selector_all("a[href]", "all => all.map(a => a.href)")
                    base = url.split("#")[0].split("?")[0].rstrip("/") + "/"
                    for link in dict.fromkeys(link.split("#")[0] for link in links):
                        if link.startswith(base) and link != base:
                            yield {"link": link}
                except PlaywrightError:
                    yield {"warning": f"{host}: the page could not be rendered"}
                finally:
                    await page.close()
            await browser.close()
    finally:
        await fetcher.aclose()
