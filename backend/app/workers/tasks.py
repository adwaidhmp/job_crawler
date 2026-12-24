"""Thin Celery wrappers. The logic lives in services, which are async and testable without a worker."""
import asyncio
from collections.abc import Awaitable, Callable

from app.core.config import get_settings
from app.core.db import dispose_engine, init_engine
from app.core.logging import log
from app.core.redis import close_redis
from app.services.contacts import service as contacts
from app.services.discovery import engine, monitoring
from app.workers.celery_app import celery_app


def run_async(work: Callable[[], Awaitable]):
    """Each task gets its own event loop, so connections must not outlive the task."""

    async def main():
        init_engine(null_pool=True)
        try:
            return await work()
        finally:
            await close_redis()
            await dispose_engine()

    return asyncio.run(main())


@celery_app.task(name="searches.run")
def run_search(session_id: int) -> None:
    if companies := run_async(lambda: engine.run_session(session_id)):
        find_contacts.delay(companies, session_id)


@celery_app.task(name="contacts.find")
def find_contacts(companies: list[str], session_id: int | None = None) -> None:
    """Runs after the search, so that results do not have to wait for it."""
    run_async(lambda: contacts.find_contacts(companies, get_settings(), session_id))


@celery_app.task(name="searches.dispatch_due", expires=55)
def dispatch_due() -> None:
    for session_id in run_async(monitoring.dispatch_due_searches):
        run_search.delay(session_id)


@celery_app.task(name="searches.recover", expires=110)
def recover() -> None:
    for session_id in run_async(monitoring.recover_stale_sessions):
        log.warning("session_requeued", session_id=session_id)
        run_search.delay(session_id)


@celery_app.task(name="jobs.check_listings", expires=3000)
def check_listings() -> None:
    log.info("listings_checked", **run_async(lambda: monitoring.check_listings(get_settings())))


@celery_app.task(name="jobs.purge_payloads")
def purge_payloads() -> None:
    log.info("payloads_purged", count=run_async(lambda: monitoring.purge_raw_payloads(get_settings())))
