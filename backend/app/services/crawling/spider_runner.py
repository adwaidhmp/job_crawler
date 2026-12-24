import asyncio
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path

from app.core.config import Settings
from app.core.logging import log
from app.services.crawling.fetcher import FetchError

BACKEND_ROOT = Path(__file__).resolve().parents[3]


async def run_spider(seeds: list[str], settings: Settings) -> AsyncIterator[dict]:
    """Run the Scrapy process and yield its items while it works."""
    if settings.career_page_render_js:
        from app.services.crawling.render import render_seeds
        found = []
        async for item in render_seeds(seeds, settings):
            if "link" in item:
                found.append(item["link"])
            else:
                yield item
        seeds = list(dict.fromkeys(seeds + found[:settings.crawl_max_pages * 40]))
    options = {
        "seeds": seeds, "user_agent": settings.crawler_user_agent, "concurrency": settings.crawl_concurrency, "retries": settings.crawl_max_retries,
        "timeout": settings.crawl_request_timeout, "max_pages": settings.crawl_max_pages * 40, "max_seconds": int(settings.crawl_source_timeout * 0.9),
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.services.crawling.spider", cwd=BACKEND_ROOT, limit=16 * 1024 * 1024,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    errors = asyncio.create_task(process.stderr.read())
    try:
        process.stdin.write(json.dumps(options).encode())
        await process.stdin.drain()
        process.stdin.close()
        async for line in process.stdout:
            try:
                yield json.loads(line)
            except ValueError:
                log.warning("spider_output_ignored", line=line[:200].decode(errors="replace"))
        if await process.wait() != 0:
            log.error("spider_failed", stderr=(await errors)[-2000:].decode(errors="replace"))
            raise FetchError("The career page crawler stopped unexpectedly")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        errors.cancel()
