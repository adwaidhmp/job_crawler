"""Looks up how to reach a company's HR team, and remembers the answer for all of the company's jobs."""
import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from psycopg.errors import UndefinedTable
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import session_scope
from app.core.logging import log
from app.models import CompanyContacts, CrawlSession, CrawlSessionJob, Job, JobMatchResult, JobSourceLink
from app.services.contacts.extract import Contact, from_text, merge, region_of
from app.services.contacts.website import Likeness, find_website, read_site
from app.services.crawling.browser import Browser, BrowserUnavailable
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.discovery.sessions import PAGE
from app.sources.career_page import HOSTED, find_boards

FRESH_FOR = timedelta(days=30)
RETRY_AFTER = timedelta(hours=1)
STALE_AFTER = timedelta(minutes=20)  # a lookup whose worker died
COMPANY_SECONDS = 150
CONCURRENCY = 8
BROWSERS = 2
BROWSER_PAGES = 5
OWN_PAGE_SOURCES = {"career_pages", "greenhouse"}  # their job links can be on the company's own site
BOARD_SOURCES = {"ashby", "lever", "jobicy", "weworkremotely"}  # their job pages name the company's website


async def claim(db: AsyncSession, companies: dict[str, str], *, again: bool = False) -> list[str]:
    """Mark companies ({normal form: name}) as being looked up. Returns those that need it, so that no company is looked up twice at once."""
    if not companies:
        return []
    now = datetime.now(UTC)
    row = {"status": "searching", "started_at": now}
    statement = insert(CompanyContacts).values([{"company_norm": k, "company": v, "items": [], "website_guessed": False} | row for k, v in sorted(companies.items()) if k])
    due = or_(CompanyContacts.checked_at.is_(None), CompanyContacts.checked_at < now - (RETRY_AFTER if again else FRESH_FOR))
    statement = statement.on_conflict_do_update(index_elements=["company_norm"], set_=row, where=(
        (CompanyContacts.status != "searching") & due | (CompanyContacts.status == "searching") & (CompanyContacts.started_at < now - STALE_AFTER)))
    return list((await db.execute(statement.returning(CompanyContacts.company_norm))).scalars())


async def claim_for_session(session_id: int, settings: Settings) -> list[str]:
    """The companies of a search worth looking up: those with the best relevant jobs, or everyone on a careers page the user chose."""
    async with session_scope() as db:
        session = await db.get(CrawlSession, session_id)
        rows = await db.execute(select(Job.company_norm, Job.company).join(CrawlSessionJob, CrawlSessionJob.job_id == Job.id).join(
            JobMatchResult, (JobMatchResult.job_id == Job.id) & (JobMatchResult.profile_id == session.profile_id)).where(
            CrawlSessionJob.session_id == session_id, JobMatchResult.score >= (0 if session.trigger == PAGE else settings.relevant_match_threshold),
        ).order_by(JobMatchResult.score.desc(), Job.id))
        companies: dict[str, str] = {}
        for key, name in rows:
            if len(companies) < settings.contact_companies_per_search:
                companies.setdefault(key, name)
        return await claim(db, companies)


async def find_contacts(companies: list[str], settings: Settings, session_id: int | None = None, fetcher: Fetcher | None = None) -> None:
    """Look up claimed companies. With the session of a careers page, that page's site is the company's if it is the only company on it."""
    own = fetcher is None
    # Most requests are to addresses that may not exist, so there is little point in trying again.
    fetcher = fetcher or Fetcher(settings.model_copy(update={"crawl_max_retries": 0, "crawl_request_timeout": 15}))
    semaphore, browsers = asyncio.Semaphore(CONCURRENCY), asyncio.Semaphore(BROWSERS)

    page_url = None
    if session_id is not None and len(companies) == 1:
        async with session_scope() as db:
            session = await db.get(CrawlSession, session_id)
            page_url = session.criteria.get("page_url") if session else None

    async def one(company: str) -> None:
        try:
            async with semaphore, asyncio.timeout(COMPANY_SECONDS):
                found, start, region = await _look_up(company, fetcher, page_url)
            if start and not any(c["kind"] == "email" for c in found["items"]):  # some sites show little without JavaScript
                try:
                    async with browsers, asyncio.timeout(COMPANY_SECONDS):
                        more = await _in_browser(start, fetcher, region)
                    found["items"] = [asdict(c) for c in merge([*(Contact(**c) for c in found["items"]), *more])]
                except Exception as exc:  # noqa: BLE001 - keep what the plain pages gave
                    log.warning("contact_browser_failed", error=type(exc).__name__)
            values = {"status": "done"} | found
        except Exception as exc:  # noqa: BLE001 - one company must not stop the rest
            log.warning("contact_lookup_failed", error=type(exc).__name__)
            values = {"status": "failed"}
        async with session_scope() as db:
            row = await db.get(CompanyContacts, company)
            if row:
                for name, value in (values | {"checked_at": datetime.now(UTC)}).items():
                    setattr(row, name, value)

    try:
        await asyncio.gather(*map(one, companies))
    finally:
        if own:
            await fetcher.aclose()


async def _look_up(company: str, fetcher: Fetcher, page_url: str | None) -> tuple[dict, list[str], str | None]:
    """What was found, and where to look again with a browser."""
    async with session_scope() as db:
        jobs = (await db.execute(select(Job.company, Job.company_url, Job.description, Job.countries, JobSourceLink.source_key, JobSourceLink.url, JobSourceLink.raw_payload)
                                 .join(JobSourceLink).where(Job.company_norm == company).order_by(Job.last_seen_at.desc()).limit(20))).all()
        others = list((await db.execute(select(Job.description).distinct(Job.company_norm).where(Job.company_norm != company).order_by(Job.company_norm, Job.id).limit(400))).scalars())
    if not jobs:
        return {"items": []}, [], None
    name = jobs[0].company
    # The raw data still has the links that the readable description lost.
    texts = [f"{j.description}\n{json.dumps(j.raw_payload, ensure_ascii=False) if j.raw_payload else ''}" for j in jobs]
    pages = [page_url] if page_url and not find_boards(page_url) else []
    pages += [j.url for j in jobs if j.source_key in OWN_PAGE_SOURCES]
    boards = list({j.source_key: j.url for j in jobs if j.source_key in BOARD_SOURCES}.values())
    likeness = Likeness(name, [j.description or "" for j in jobs], [text or "" for text in others])
    website, guessed = await find_website(name, texts, [j.company_url for j in jobs if j.company_url] + pages, boards, likeness, fetcher)
    if website is None:
        return {"items": [], "website": None, "website_guessed": False}, [], None
    countries = sorted({c for j in jobs for c in j.countries})
    region = region_of(website, countries)
    start = list(dict.fromkeys([website, *(p for p in pages[:1] if not HOSTED.search(urlsplit(p).hostname or ""))]))

    async def fetch(url: str) -> tuple[str, str]:
        if not await fetcher.robots_allowed(url):
            raise FetchError("robots.txt disallows this page")
        page = await fetcher.get(url, cache_ttl=86400, min_interval=0.5)
        return page.url, page.text

    contacts, _ = await read_site(start, fetch, region)
    return {"items": [asdict(c) for c in contacts], "website": website, "website_guessed": guessed}, start, region


async def _in_browser(start: list[str], fetcher: Fetcher, region: str | None) -> list[Contact]:
    try:
        async with Browser(fetcher.settings) as browser:
            async def render(url: str) -> tuple[str, str]:
                if not await fetcher.robots_allowed(url):
                    raise FetchError("robots.txt disallows this page")
                page = await browser.open(url)
                return page.url, page.html

            return (await read_site(start, render, region, BROWSER_PAGES, 30))[0]
    except BrowserUnavailable:
        return []


def contacts_out(job: Job, row: CompanyContacts | None) -> dict:
    """What to show for one job: contacts in its own posting first, then those of the company."""
    posting = from_text(job.description or "", region=region_of(None, list(job.countries or [])))
    stored = [Contact(**item) for item in row.items] if row else []
    status = row.status if row else "none"
    if status == "searching" and row.started_at < datetime.now(UTC) - STALE_AFTER:
        status = "none"
    return {"status": status, "website": row.website if row else None, "website_guessed": bool(row and row.website_guessed),
            "checked_at": row.checked_at if row else None, "items": [asdict(c) for c in merge([*posting, *stored])]}


async def contacts_of(db: AsyncSession, jobs: list[Job]) -> dict[str, CompanyContacts]:
    names = {j.company_norm for j in jobs}
    if not names:
        return {}
    try:
        async with db.begin_nested():
            return {r.company_norm: r for r in (await db.execute(select(CompanyContacts).where(CompanyContacts.company_norm.in_(names)))).scalars()}
    except ProgrammingError as exc:
        if not isinstance(exc.orig, UndefinedTable):
            raise
        log.warning("contacts_table_missing", hint="run: alembic upgrade head")  # new code, old database: jobs are still listed
        return {}

