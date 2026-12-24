"""Runs one search: queries every source at once, stores what it finds as it arrives, then ranks it."""
import asyncio
import contextlib
import json
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import ValidationError
from redis.asyncio.lock import Lock
from redis.exceptions import LockError, RedisError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import Settings, get_settings
from app.core.db import session_scope
from app.core.logging import log
from app.core.redis import get_redis
from app.models import CrawlSession, CrawlSessionJob, CrawlSourceRun, JobMatchResult, JobSource
from app.schemas.jobs_internal import NormalizedJob, RawJob, SearchQuery
from app.schemas.search import SearchCriteria
from app.services.contacts.service import claim_for_session
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.deduplication.service import ingest, lock_companies
from app.services.discovery.sessions import PAGE
from app.services.matching.ai import AIMatcher
from app.services.matching.rules import is_candidate, too_old
from app.services.matching.service import match_with_ai, match_with_rules
from app.services.notifications.service import notify_failure, notify_search_results
from app.sources.base import SourceAdapter, all_sources
from app.sources.career_page import CareerPage
from app.utils.taxonomy import parse_place, related_titles
from app.utils.text import norm_company

TERMINAL = ("completed", "partial", "failed")
BATCH_SIZE = 25
HEARTBEAT_SECONDS = 15
# Renewed by the heartbeat. It must run out before monitoring.STALE_AFTER, or a search whose worker died cannot be resumed.
LOCK_SECONDS = 120
PAGE_SECONDS = 300  # one careers page may take longer than one of many sources


async def sync_sources(db) -> None:
    """Keep the job_sources table in step with the adapters in code."""
    for key, cls in all_sources().items():
        values = {"name": cls.info.name, "homepage": cls.info.homepage, "kind": cls.info.kind, "access_notes": cls.info.access_notes}
        await db.execute(insert(JobSource).values(key=key, consecutive_failures=0, **values).on_conflict_do_update(index_elements=["key"], set_=values))


async def publish(session_id: int) -> None:
    """Tell listeners that something changed. They read the actual numbers from the database."""
    with contextlib.suppress(RedisError, OSError):
        await get_redis().publish(f"progress:{session_id}", "1")


def build_query(criteria: SearchCriteria, ai_titles: list[str]) -> SearchQuery:
    # "Worldwide" must not be narrowed to the countries listed next to it. "Remote Worldwide" next to a country keeps the
    # country: sources that filter by country also return the jobs that are open to everyone.
    anywhere = any(v.lower() == "worldwide" for v in criteria.locations)
    countries = () if anywhere else tuple(dict.fromkeys(c for place in criteria.locations for c in parse_place(place).countries))
    titles = related_titles(criteria.role)
    known = {t.lower() for t in titles}
    return SearchQuery(
        role=criteria.role, titles=tuple(titles + [t for t in ai_titles if t.lower() not in known]), skills=tuple(criteria.skills),
        locations=tuple(criteria.locations), countries=countries, work_modes=tuple(criteria.work_modes), posted_within_days=criteria.posted_within_days)


@dataclass
class _Found:
    source_key: str
    job: NormalizedJob
    payload: dict


@dataclass
class _Run:
    adapter: SourceAdapter
    status: str = "pending"
    scanned: int = 0
    message: str | None = None
    kept: int = 0
    invalid: int = 0
    finished: bool = False


@dataclass
class Discovery:
    session_id: int
    settings: Settings
    criteria: SearchCriteria
    profile_id: int
    adapters: dict[str, SourceAdapter]
    ai_titles: tuple[str, ...] = ()
    page: bool = False  # one careers page the user chose: keep every job on it, whatever the criteria say
    runs: dict[str, _Run] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.queue: asyncio.Queue[_Found | None] = asyncio.Queue(maxsize=500)
        self.excluded = {norm_company(c) for c in self.criteria.excluded_companies}
        self.known_before: set[int] = set()
        self.fresh: set[int] = set()

    async def crawl(self, query: SearchQuery) -> None:
        semaphore = asyncio.Semaphore(self.settings.crawl_concurrency)
        async with asyncio.TaskGroup() as group:
            consumer = group.create_task(self._consume())
            reporter = group.create_task(self._report_scanned())
            producers = [group.create_task(self._produce(run, query, semaphore)) for run in self.runs.values()]
            await asyncio.gather(*producers)
            await self.queue.put(None)
            await consumer
            reporter.cancel()

    async def _produce(self, run: _Run, query: SearchQuery, semaphore: asyncio.Semaphore) -> None:
        """Run one source. Whatever goes wrong here is recorded for this source only."""
        key = run.adapter.info.key
        async with semaphore:
            run.status = "running"
            await self._save_run(key, status="running", started_at=datetime.now(UTC))
            try:
                async with asyncio.timeout(self.settings.crawl_source_timeout):
                    await self._read_source(run, query)
                run.status = "partial" if run.adapter.warnings else "succeeded"
                run.message = "; ".join(run.adapter.warnings[:6]) or None
            except TimeoutError:
                run.status = "partial" if run.kept or run.scanned else "failed"
                run.message = f"Stopped after {self.settings.crawl_source_timeout:.0f} seconds; results may be incomplete"
            except FetchError as exc:
                run.status, run.message = ("partial" if run.kept else "failed"), str(exc)
            except Exception as exc:  # noqa: BLE001 - one broken source must never stop the search
                log.exception("source_crashed", source=key)
                run.status, run.message = ("partial" if run.kept else "failed"), f"Unexpected data from this source ({type(exc).__name__})"
            if run.invalid:
                run.message = "; ".join(filter(None, [run.message, f"{run.invalid} listings had incomplete data and were left out"]))
        run.finished = True
        await self._save_run(key, status=run.status, message=(run.message or None) and run.message[:1000], listings_scanned=run.scanned, finished_at=datetime.now(UTC))
        if not self.page:
            await self._save_health(key, run)
        await publish(self.session_id)

    async def _read_source(self, run: _Run, query: SearchQuery) -> None:
        # Closing the generator also stops whatever it started, such as the spider process.
        async with contextlib.aclosing(run.adapter.search_jobs(query)) as listings:
            await self._read_listings(run, listings)

    async def _read_listings(self, run: _Run, listings: AsyncIterator[RawJob]) -> None:
        seen: set[str] = set()
        batch = []
        async for raw in listings:
            if raw.external_id in seen:
                continue
            seen.add(raw.external_id)
            run.scanned += 1
            if not self.page and not is_candidate(self.criteria, raw.title, raw.location, raw.remote, self.ai_titles):
                continue
            if run.kept + len(batch) >= self.settings.crawl_max_jobs_per_source:
                run.adapter.warnings.append(f"Stopped at the limit of {self.settings.crawl_max_jobs_per_source} matching listings")
                break
            batch.append(raw)
            if len(batch) >= run.adapter.detail_concurrency:
                await asyncio.gather(*(self._complete(run, r) for r in batch))
                batch = []
        await asyncio.gather(*(self._complete(run, r) for r in batch))

    async def _complete(self, run: _Run, raw: RawJob) -> None:
        """Read one listing in full and pass it on, unless its details rule it out."""
        try:
            job = run.adapter.normalize_job(await run.adapter.fetch_job_details(raw))
        except FetchError as exc:
            if exc.status not in (404, 410):  # closed between listing and reading it
                run.adapter.warnings.append(str(exc))
            return
        except (ValidationError, KeyError, TypeError, AttributeError) as exc:
            log.info("listing_invalid", source=run.adapter.info.key, error=type(exc).__name__)
            job = None
        if job is None:
            run.invalid += 1
            return
        if job.expires_at and job.expires_at < datetime.now(UTC):
            return
        if not self.page and (norm_company(job.company) in self.excluded or too_old(self.criteria, job.posted_at)):
            return
        run.kept += 1
        await self.queue.put(_Found(run.adapter.info.key, job, raw.payload))

    async def _consume(self) -> None:
        """Single writer: takes listings off the queue in small batches and commits each batch."""
        done = False
        while not done:
            batch = [await self.queue.get()]
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(0.75):
                    while len(batch) < BATCH_SIZE and batch[-1] is not None:
                        batch.append(await self.queue.get())
            if batch[-1] is None:
                done = True
                batch.pop()
            if batch:
                await self._store(batch)
                await publish(self.session_id)

    async def _store(self, batch: list[_Found]) -> None:
        async with session_scope() as db:
            await lock_companies(db, [f.job.company for f in batch])
            job_ids: list[int] = []
            kept, new, added, added_new = Counter(), Counter(), 0, 0
            for found in batch:
                try:
                    async with db.begin_nested():
                        result = await ingest(db, found.job, json.loads(json.dumps(found.payload, default=str).replace("\\u0000", "")))
                except Exception:  # noqa: BLE001 - skip the listing, keep the batch
                    log.exception("ingest_failed", source=found.source_key)
                    continue
                job_id = result.job.id
                job_ids.append(job_id)
                inserted = (await db.execute(insert(CrawlSessionJob).values(session_id=self.session_id, job_id=job_id, is_new=result.is_new)
                                             .on_conflict_do_nothing().returning(CrawlSessionJob.job_id))).first()
                kept[found.source_key] += 1
                new[found.source_key] += result.is_new
                added += inserted is not None
                added_new += inserted is not None and result.is_new
            unique = list(dict.fromkeys(job_ids))
            self.fresh |= set(unique) - self.known_before
            await match_with_rules(db, self.profile_id, self.criteria, unique, self.settings, self.ai_titles)
            await _lock_session(db, self.session_id)
            for key in sorted(kept):
                await db.execute(update(CrawlSourceRun).where(CrawlSourceRun.session_id == self.session_id, CrawlSourceRun.source_key == key)
                                 .values(jobs_kept=CrawlSourceRun.jobs_kept + kept[key], jobs_new=CrawlSourceRun.jobs_new + new[key]))
            await db.execute(update(CrawlSession).where(CrawlSession.id == self.session_id).values(
                jobs_found=CrawlSession.jobs_found + added, jobs_new=CrawlSession.jobs_new + added_new))

    async def _report_scanned(self) -> None:
        """Write scan counts once a second while sources are being read."""
        last = None
        while True:
            await asyncio.sleep(1)
            counts = {k: r.scanned for k, r in self.runs.items() if r.status == "running" and not r.finished}
            if counts and counts != last:
                last = counts
                async with session_scope() as db:
                    await _lock_session(db, self.session_id)
                    for key, scanned in sorted(counts.items()):
                        await db.execute(update(CrawlSourceRun).where(
                            CrawlSourceRun.session_id == self.session_id, CrawlSourceRun.source_key == key, CrawlSourceRun.finished_at.is_(None),
                        ).values(listings_scanned=scanned))
                    await _refresh_scanned(db, self.session_id)
                await publish(self.session_id)

    async def _save_run(self, key: str, **values) -> None:
        async with session_scope() as db:
            await _lock_session(db, self.session_id)
            await db.execute(update(CrawlSourceRun).where(CrawlSourceRun.session_id == self.session_id, CrawlSourceRun.source_key == key).values(**values))
            await _refresh_scanned(db, self.session_id)
        await publish(self.session_id)

    async def _save_health(self, key: str, run: _Run) -> None:
        now = datetime.now(UTC)
        if run.status == "failed":
            values = {"last_failure_at": now, "last_error": run.message, "consecutive_failures": JobSource.consecutive_failures + 1}
        else:
            values = {"last_success_at": now, "last_error": run.message if run.status == "partial" else None, "consecutive_failures": 0}
        async with session_scope() as db:
            await db.execute(update(JobSource).where(JobSource.key == key).values(**values))


async def _lock_session(db, session_id: int) -> None:
    """Progress is written by several tasks at once. All of them lock the session row first, which rules out deadlocks.

    FOR NO KEY UPDATE does not conflict with the share lock that inserting crawl_session_jobs rows already holds.
    """
    await db.execute(select(CrawlSession.id).where(CrawlSession.id == session_id).with_for_update(key_share=True))


async def _refresh_scanned(db, session_id: int) -> None:
    total = select(func.coalesce(func.sum(CrawlSourceRun.listings_scanned), 0)).where(CrawlSourceRun.session_id == session_id).scalar_subquery()
    await db.execute(update(CrawlSession).where(CrawlSession.id == session_id).values(listings_scanned=total))


async def _set_session(session_id: int, **values) -> None:
    async with session_scope() as db:
        await db.execute(update(CrawlSession).where(CrawlSession.id == session_id).values(**values))
    await publish(session_id)


async def _heartbeat(session_id: int, lock: Lock) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            await lock.reacquire()
            async with session_scope() as db:
                await db.execute(update(CrawlSession).where(CrawlSession.id == session_id).values(heartbeat_at=datetime.now(UTC)))
        except Exception as exc:  # noqa: BLE001 - a missed beat is retried
            log.warning("heartbeat_failed", session_id=session_id, error=str(exc))


async def run_session(session_id: int, settings: Settings | None = None, fetcher: Fetcher | None = None, matcher: AIMatcher | None = None) -> list[str]:
    """Entry point for the worker. Safe to call again after a crash: finished sources are not repeated.

    Returns the companies whose contact details should be looked up next.
    """
    settings = settings or get_settings()
    lock = get_redis().lock(f"session-lock:{session_id}", timeout=LOCK_SECONDS, blocking=False)
    if not await lock.acquire():
        log.info("session_already_running", session_id=session_id)
        return []
    beat = asyncio.create_task(_heartbeat(session_id, lock))
    try:
        async with asyncio.timeout(settings.crawl_session_timeout):
            return await _run(session_id, settings, fetcher, matcher)
    except TimeoutError:
        await _fail(session_id, "The search took too long and was stopped. Results found so far were kept.")
    except Exception:  # noqa: BLE001
        log.exception("session_failed", session_id=session_id)
        await _fail(session_id, "The search stopped because of an internal error. Results found so far were kept.")
    finally:
        beat.cancel()
        with contextlib.suppress(LockError, RedisError):
            await lock.release()
    return []


async def _run(session_id: int, settings: Settings, fetcher: Fetcher | None, matcher: AIMatcher | None) -> list[str]:
    own_fetcher, own_matcher = fetcher is None, matcher is None and settings.ai_configured
    fetcher = fetcher or Fetcher(settings)
    if own_matcher:
        matcher = AIMatcher(settings)
    try:
        now = datetime.now(UTC)
        async with session_scope() as db:
            await sync_sources(db)
            session = await db.get(CrawlSession, session_id)
            if session is None or session.status in TERMINAL:
                return []
            session.status, session.heartbeat_at, session.attempts = "crawling", now, session.attempts + 1
            session.started_at = session.started_at or now
            criteria = SearchCriteria.model_validate(session.criteria)
            profile_id, trigger = session.profile_id, session.trigger
            if trigger == PAGE:
                settings = settings.model_copy(update={"crawl_source_timeout": max(settings.crawl_source_timeout, PAGE_SECONDS)})
                adapters = {CareerPage.info.key: CareerPage(fetcher, settings, session.criteria["page_url"])}
            else:
                adapters = {key: cls(fetcher, settings) for key, cls in all_sources().items()}
            finished = set((await db.execute(select(CrawlSourceRun.source_key).where(
                CrawlSourceRun.session_id == session_id, CrawlSourceRun.status.in_(("succeeded", "partial"))))).scalars())
            discovery = Discovery(session_id, settings, criteria, profile_id, adapters, page=trigger == PAGE)
            for key, adapter in adapters.items():
                if key in finished:
                    continue
                try:
                    status = adapter.get_source_status()
                    values = {"status": "pending" if status.available else "skipped", "message": status.reason, "started_at": None, "finished_at": None}
                    ready = status.available
                except Exception as exc:  # noqa: BLE001 - one broken source must never stop the search
                    log.exception("source_crashed", source=key)
                    values = {"status": "failed", "message": f"This source could not be started ({type(exc).__name__})", "started_at": None, "finished_at": now}
                    ready = False
                await db.execute(insert(CrawlSourceRun).values(session_id=session_id, source_key=key, listings_scanned=0, jobs_kept=0, jobs_new=0, **values)
                                 .on_conflict_do_update(index_elements=["session_id", "source_key"], set_=values | {"jobs_kept": 0, "jobs_new": 0}))
                if ready:
                    discovery.runs[key] = _Run(adapter)
            discovery.known_before = set((await db.execute(select(JobMatchResult.job_id).where(JobMatchResult.profile_id == profile_id))).scalars())
        await publish(session_id)

        ai_titles = await matcher.related_titles(criteria.role) if matcher else []
        discovery.ai_titles = tuple(ai_titles)
        await discovery.crawl(build_query(criteria, ai_titles))

        await _set_session(session_id, status="matching")
        async with session_scope() as db:
            job_ids = list((await db.execute(select(CrawlSessionJob.job_id).where(CrawlSessionJob.session_id == session_id))).scalars())
        ai_status, analysed = "disabled", 0
        if matcher and settings.ai_max_jobs_per_search and job_ids:
            async def on_progress(count: int) -> None:
                await _set_session(session_id, jobs_ai_analyzed=count)
            ai_status, analysed = await match_with_ai(matcher, profile_id, criteria, job_ids, settings, discovery.ai_titles, on_progress)
        companies = await claim_for_session(session_id, settings) if settings.contact_companies_per_search else []
        await _finish(session_id, settings, trigger, ai_status, analysed, sorted(discovery.fresh))
        return companies
    finally:
        if own_fetcher:
            await fetcher.aclose()
        if own_matcher:
            await matcher.aclose()


async def _finish(session_id: int, settings: Settings, trigger: str, ai_status: str, analysed: int, fresh: list[int]) -> None:
    async with session_scope() as db:
        session = await db.get(CrawlSession, session_id)
        statuses = list((await db.execute(select(CrawlSourceRun.status).where(CrawlSourceRun.session_id == session_id, CrawlSourceRun.status != "skipped"))).scalars())
        if not statuses:
            session.status, session.error = "failed", "No job sources are enabled."
        elif all(s == "failed" for s in statuses):
            session.status, session.error = "failed", "The page could not be read." if trigger == PAGE else "None of the job sources could be reached."
        else:
            session.status = "completed" if all(s == "succeeded" for s in statuses) else "partial"
        session.jobs_matched = (await db.execute(select(func.count()).select_from(CrawlSessionJob).join(
            JobMatchResult, (JobMatchResult.job_id == CrawlSessionJob.job_id) & (JobMatchResult.profile_id == session.profile_id),
        ).where(CrawlSessionJob.session_id == session_id, JobMatchResult.score >= settings.relevant_match_threshold))).scalar_one()
        session.ai_status, session.jobs_ai_analyzed, session.finished_at = ai_status, analysed, datetime.now(UTC)
        if trigger == "scheduled":
            if session.status == "failed":
                await notify_failure(db, session, session.error)
            else:
                await notify_search_results(db, session, fresh, settings)
    await publish(session_id)


async def _fail(session_id: int, message: str) -> None:
    async with session_scope() as db:
        session = await db.get(CrawlSession, session_id)
        if session is None or session.status in TERMINAL:
            return
        await db.execute(update(CrawlSourceRun).where(CrawlSourceRun.session_id == session_id, CrawlSourceRun.status.in_(("pending", "running")))
                         .values(status="failed", message="Stopped before it finished", finished_at=datetime.now(UTC)))
        session.status, session.error, session.finished_at = "failed", message, datetime.now(UTC)
        if session.trigger == "scheduled":
            await notify_failure(db, session, message)
    await publish(session_id)
