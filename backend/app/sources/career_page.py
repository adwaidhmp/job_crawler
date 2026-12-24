"""One careers page that the user pasted: find its jobs by following the links on it.

Tried in this order:
1. Job boards the page uses (Greenhouse, Lever, Ashby), read through their public APIs.
2. Links to job pages. Their schema.org data is used when there is any, and otherwise their visible text.
3. The same again in a browser, for pages that build their list with JavaScript.
"""
import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urldefrag, urljoin, urlsplit

import tldextract
from bs4 import BeautifulSoup

from app.core.config import Settings
from app.core.logging import log
from app.schemas.jobs_internal import RawJob, SearchQuery
from app.services.crawling.browser import Browser, BrowserUnavailable
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.crawling.safety import UnsafeUrlError, is_prohibited_domain, validate_url
from app.sources.base import SourceAdapter
from app.sources.company_boards import Ashby, CompanyBoards, Greenhouse, Lever
from app.sources.web_pages import JOB_LINK, SKIP_LINK, CareerPages, job_postings, normalize_posting, raw_from_posting
from app.utils.text import html_to_text, norm_title, norm_url, stable_hash

MAX_DEPTH = 2  # careers page → department or location page → job
MAX_BOARDS = 5
CONCURRENCY = 3

_domain = tldextract.TLDExtract(suffix_list_urls=())  # the bundled list; never downloads one
BOARD_LINKS: list[tuple[type[CompanyBoards], re.Pattern]] = [
    (Greenhouse, re.compile(r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/embed/job_board(?:/js)?\?(?:[^\"'\s]*&(?:amp;)?)?for=([\w-]+)")),
    (Greenhouse, re.compile(r"(?:boards-api\.greenhouse\.io/v1/boards|(?:job-)?boards(?:\.eu)?\.greenhouse\.io)/(?!embed\b|v1\b)([\w-]+)")),
    (Lever, re.compile(r"(?:jobs\.lever\.co|api\.lever\.co/v0/postings)/([\w.-]+)")),
    (Ashby, re.compile(r"(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/([\w.%-]+)")),
]
# Sites on which many companies keep their careers pages. A link to one of them can be a job although it leaves the company's site.
HOSTED = re.compile(r"(^|\.)(workable\.com|smartrecruiters\.com|zohorecruit\.(com|in|eu)|keka\.com|freshteam\.com|darwinbox\.(com|in)|bamboohr\.com|recruitee\.com|"
                    r"teamtailor\.com|personio\.(com|de)|breezy\.hr|myworkdayjobs\.com|icims\.com|jobvite\.com|applytojob\.com|greythr\.com|zwayam\.com|peoplestrong\.com)$")
_JOB_QUERY = re.compile(r"^(\w*job\w*|\w*id|position|opening|vacancy)$", re.I)
_PAGE_QUERY = re.compile(r"^(page|paged|pg|p|offset|start|startrow)$", re.I)
_PAGE_PATH = re.compile(r"/page/\d+/?$", re.I)
_NOT_A_PAGE = re.compile(r"\.(xml|rss|atom|json|ics|csv|xlsx?|pptx?)$|/(feed|rss)/?$", re.I)
_LISTED_UNDER = re.compile(r"/([\w-]*(jobs?|positions?|openings?|vacanc(y|ies)|roles?))/[^/]+/?$", re.I)  # /open-positions/designer
_ABOUT = re.compile(r"/[^/]*(life-?(at|in)|culture|benefits|perks|values|diversity|inclusion|faq|hiring-process|how-we-hire|interview|testimonial|our-team)[^/]*/?$", re.I)
_GENERIC = re.compile(
    r"^\W*((view|see|read|learn|know|find out|apply|click)\b.{0,20}|show (more|all|details?)|details?|more|careers?|jobs?|home|open (positions?|roles?)|(current|job) openings?|openings?|vacanc(y|ies)|"
    r"join (us|our team)|work with us|we.?(re| are) hiring.*|(job )?description|all jobs|careers? (at|with|in) .*|jobs (at|in) .*|life at .*)\W*$", re.I)
_STRONG = re.compile(r"responsibilit|requirements?\b|qualifications?\b|job description|about the (role|job|position)|what you.{1,3}ll (do|need|bring)|key skills|"
                     r"skills required|required skills|who you are|role overview|job summary|must[- ]have|nice[- ]to[- ]have|wh(o|at) we.{1,4}re looking for|"
                     r"you.{1,3}ll be (doing|working)|\b\d+\+? ?(years|yrs)", re.I)
_WEAK = (re.compile(r"\bapply\b", re.I), re.compile(r"\bexperience\b", re.I), re.compile(r"\bskills?\b", re.I),
         re.compile(r"full[- ]?time|part[- ]?time|internship|contract\b|permanent", re.I), re.compile(r"\blocation\b|remote|hybrid|on-?site", re.I))


def site_of(url: str) -> str:
    return _domain(url).top_domain_under_public_suffix or urlsplit(url).hostname or ""


@dataclass(frozen=True)
class Link:
    url: str
    text: str = ""
    depth: int = 0


def find_boards(text: str) -> list[tuple[type[CompanyBoards], str]]:
    found = {(cls, unquote(slug).rstrip(".")): None for cls, pattern in BOARD_LINKS for slug in pattern.findall(text)}
    return [(cls, slug) for cls, slug in found if re.fullmatch(r"[\w.-]+", slug)]


def site_name(soup: BeautifulSoup, url: str) -> str:
    tag = soup.find("meta", property="og:site_name")
    name = re.sub(r"\b(careers?|jobs?)\b", "", str(tag.get("content") or ""), flags=re.I).strip(" -–|:") if tag else ""
    if HOSTED.search(urlsplit(url).hostname or ""):  # acme.keka.com, apply.workable.com/acme
        label = (urlsplit(url).hostname or "").split(".")[0]
        slug = next((p for p in urlsplit(url).path.split("/") if p), "")
        return (slug if label in ("apply", "jobs", "careers", "www") and slug else label).replace("-", " ").title()
    return (name or _domain(url).domain.replace("-", " ").title())[:200]


def find_links(soup: BeautifulSoup, page: Link, seed_url: str) -> list[Link]:
    """Links that may lead to a job, or to more of the list."""
    seed = urlsplit(seed_url)
    hosted = bool(HOSTED.search(seed.hostname or ""))  # many companies share the domain, so stay on this one's host
    job_host = hosted or bool(JOB_LINK.search((seed.hostname or "").split(".")[0]))
    base = seed.path.rstrip("/") + "/"
    found: dict[str, Link] = {}
    for a in soup.find_all("a", href=True):
        try:
            url = urldefrag(urljoin(page.url, a["href"].strip())).url
            parts = urlsplit(url)
        except ValueError:
            continue
        same_site = parts.hostname == seed.hostname if hosted else site_of(url) == site_of(seed_url)
        elsewhere = not hosted and bool(HOSTED.search(parts.hostname or ""))
        if parts.scheme not in ("http", "https") or not (same_site or elsewhere) or is_prohibited_domain(url):
            continue
        if SKIP_LINK.search(parts.path) or _NOT_A_PAGE.search(parts.path) or norm_url(url) in (norm_url(page.url), norm_url(seed_url)):
            continue
        keys = [k for k, _ in parse_qsl(parts.query)]
        listing = parts.path.rstrip("/") == urlsplit(page.url).path.rstrip("/")
        if (listing and any(_PAGE_QUERY.match(k) for k in keys)) or (_PAGE_PATH.search(parts.path) and (JOB_LINK.search(parts.path) or parts.path.startswith(base))):
            found.setdefault(url, Link(url, "", page.depth))  # the next page of the same list
            continue
        if listing and not any(_JOB_QUERY.match(k) for k in keys):
            continue  # the same list, sorted or filtered
        if a.find_parent(["nav", "footer"]):
            continue
        below = parts.hostname == seed.hostname and parts.path.startswith(base) and (base != "/" or job_host)
        if below or not same_site or JOB_LINK.search(parts.path) or any(_JOB_QUERY.match(k) and "id" not in k.lower() for k in keys):
            text = _text(a.find(re.compile(r"^h[1-6]$")) or a)  # a card: its heading, not all of its text
            known = found.get(url)
            if known is None or (not known.text or _GENERIC.match(known.text)) and text:  # a card often links twice: the title, and “Apply”
                found[url] = Link(url, text[:200], page.depth + 1)
    return list(found.values())


def headings(soup: BeautifulSoup) -> list[str]:
    return [_text(h) for h in soup.find_all("h1", limit=5)]


def _text(tag) -> str:
    return " ".join(tag.get_text(" ").split())


def guess_posting(soup: BeautifulSoup, link: Link, company: str, site_headings: list[str] = ()) -> dict | None:
    """Read a job page that has no structured data. Returns the same shape as schema.org, or None when it does not look like a job.

    site_headings are those of the careers page. Repeated on a job page, they are a banner and not the job's title.
    """
    title = _title(soup, link, site_headings)
    places = {re.sub(r"^\W*(job )?locations?\W*", "", _text(tag), flags=re.I) for tag in soup.find_all(class_=re.compile(r"location", re.I))
              if not tag.find(["select", "input"])}
    places = [p for p in places if 2 < len(p) <= 80]
    place = places[0] if len(places) == 1 else None  # several usually means a list of other jobs
    content = soup.find("main") or soup.find("article") or soup.body or soup
    for tag in content.find_all(["script", "style", "nav", "footer", "form", "aside", "noscript", "iframe", "svg"]):
        tag.decompose()
    markup = str(content)
    text = html_to_text(markup)
    path = urlsplit(link.url).path
    signs = len({m.group(0).lower() for m in _STRONG.finditer(text)})
    likely = _LISTED_UNDER.search(path) or signs >= (1 if re.search(r"\d{4,}", link.url) else 2)
    if not title or len(text) < 200 or not likely or _ABOUT.search(path) or sum(bool(p.search(text)) for p in _WEAK) < 2:
        return None
    return {"@type": "JobPosting", "title": title, "description": markup, "hiringOrganization": {"name": company}, "jobLocation": place}


def _title(soup: BeautifulSoup, link: Link, site_headings: list[str]) -> str | None:
    og = soup.find("meta", property="og:title")
    names = [str(og.get("content") or "") if og else "", soup.title.get_text() if soup.title else ""]
    parts = [re.split(r"\s+[|–—-]\s+|\s*\|\s*", " ".join(n.split()))[0] for n in names]
    for candidate in (*(h for h in headings(soup) if h not in site_headings), link.text, *parts):
        if 3 <= len(candidate) <= 150 and not _GENERIC.match(candidate):
            # Some headings go on with the company and the place. The link has just the title.
            return link.text if len(link.text) > 5 and candidate.startswith(link.text) else candidate
    return None


class CareerPage(SourceAdapter):
    """Not registered: it runs for a page the user gave, never as part of a normal search."""

    info = CareerPages.info
    detail_concurrency = Greenhouse.detail_concurrency

    def __init__(self, fetcher: Fetcher, settings: Settings, url: str) -> None:
        super().__init__(fetcher, settings)
        self.url = url
        self.max_pages = settings.crawl_max_pages * 20
        self._boards: dict[str, CompanyBoards] = {}  # by external_id: which board a listing came from

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        for read in (self._read_directly, self._read_in_browser):
            found = False
            async for raw in read():
                found = True
                yield raw
            if found:
                return
        self.warnings.append("No jobs were recognised on this page. Try the link of the page that lists the open positions")

    async def _read_directly(self) -> AsyncIterator[RawJob]:
        page = (self.url, "") if find_boards(self.url) else await self._fetch(self.url)
        found = False
        async for raw in self._read_boards(find_boards(f"{self.url}\n{page[1]}")):
            found = True
            yield raw
        if not found and page[1]:
            async for raw in self._follow(page, self._fetch):
                yield raw

    async def _read_in_browser(self) -> AsyncIterator[RawJob]:
        if find_boards(self.url):
            return
        self.warnings.clear()  # what the first attempt could not open does not matter any more
        try:
            async with Browser(self.settings) as browser:
                async for raw in self._read_rendered(browser):
                    yield raw
        except BrowserUnavailable:
            self.warnings.append("This page may build its list with JavaScript. Reading such pages needs a browser on the server (see README)")

    async def _read_rendered(self, browser: Browser) -> AsyncIterator[RawJob]:
        async def render(url: str) -> tuple[str, str]:
            await self._check_robots(url)
            page = await browser.open(url)
            requested.extend(page.requested)
            return page.url, page.html

        async def read(url: str) -> tuple[str, str]:
            page = await self._fetch(url)  # job pages often have their data without JavaScript, even when the list does not
            return page if job_postings(page[1]) else await render(url)

        requested: list[str] = []
        page = await render(self.url)
        found = False
        async for raw in self._read_boards(find_boards("\n".join([page[1], *requested]))):
            found = True
            yield raw
        if not found:
            async for raw in self._follow(page, read):
                yield raw

    async def _check_robots(self, url: str) -> None:
        if not await self.fetcher.robots_allowed(url):
            raise FetchError(f"{urlsplit(url).hostname} does not allow this page to be read automatically (robots.txt)")

    async def _fetch(self, url: str) -> tuple[str, str]:
        await self._check_robots(url)
        page = await self.fetcher.get(url, cache_ttl=1800)
        return page.url, page.text

    async def _read_boards(self, boards: list[tuple[type[CompanyBoards], str]]) -> AsyncIterator[RawJob]:
        for cls, slug in boards[:MAX_BOARDS]:
            adapter = cls(self.fetcher, self.settings)
            try:
                listings = adapter.listings(slug, await adapter.get_json(adapter.board_url(slug)))
            except FetchError as exc:
                self.warnings.append(f"{slug}: {exc}")
                continue
            for raw in listings:
                self._boards[raw.external_id] = adapter
                yield raw

    async def _follow(self, page: tuple[str, str], read) -> AsyncIterator[RawJob]:
        seed = Link(page[0])
        soup = BeautifulSoup(page[1], "lxml")
        company, banner = site_name(soup, seed.url), headings(soup)
        postings = job_postings(page[1])
        queue = find_links(soup, seed, seed.url)
        raws, summaries = self._read_list(postings, queue, seed.url, company)
        for raw in raws:
            yield raw
        if len(postings) == 1 and not summaries:
            return  # the link was to one job, not to a list
        seen = {norm_url(seed.url)} | {norm_url(link.url) for link in queue}
        pages, failed, found = 0, 0, bool(raws)
        while queue and pages < self.max_pages:
            batch, queue = queue[:CONCURRENCY], queue[CONCURRENCY:]
            batch = batch[:self.max_pages - pages]
            pages += len(batch)
            for link, result in zip(batch, await asyncio.gather(*(self._open(link, read) for link in batch)), strict=True):
                summary = summaries.pop(link.url, None)
                if result is None:
                    if summary and (raw := self._raw(summary, link.url, company)):
                        found = True
                        yield raw
                    else:
                        failed += 1
                    continue
                url, html = result
                if norm_url(url) == norm_url(seed.url):
                    continue  # the link led back to the careers page
                soup = BeautifulSoup(html, "lxml")
                same_list = link.depth == seed.depth
                postings = job_postings(html)
                more = find_links(soup, Link(url, link.text, link.depth), seed.url) if link.depth < MAX_DEPTH and (same_list or len(postings) != 1) else []
                if not postings and not same_list and (guess := guess_posting(soup, link, company, banner)):
                    postings, more = [guess], []
                raws, new_summaries = self._read_list(postings or ([summary] if summary else []), more, url, company)
                summaries |= new_summaries
                for raw in raws:
                    found = True
                    yield raw
                for new in more:
                    if (key := norm_url(new.url)) not in seen:
                        seen.add(key)
                        queue.append(new)
        if queue:
            for url, summary in summaries.items():
                if raw := self._raw(summary, url, company):
                    yield raw
            self.warnings.append(f"Stopped after {pages} pages, so some jobs may be missing")
        if failed:
            self.warnings.append(f"{failed} linked {'page' if failed == 1 else 'pages'} could not be opened")
        if not found and _LISTED_UNDER.search(urlsplit(seed.url).path) and (guess := guess_posting(BeautifulSoup(page[1], "lxml"), seed, company)) and (raw := self._raw(guess, seed.url, company)):
            yield raw  # nothing to follow, but the page itself describes a job

    async def _open(self, link: Link, read) -> tuple[str, str] | None:
        try:
            return await read(validate_url(link.url))
        except (FetchError, UnsafeUrlError) as exc:
            log.info("career_link_skipped", host=urlsplit(link.url).hostname, reason=str(exc))
            return None

    def _read_list(self, postings: list[dict], links: list[Link], url: str, company: str) -> tuple[list[RawJob], dict[str, dict]]:
        """Listings found on one page, and summaries by link.

        A list often holds just a summary of each job, without its address. The linked page is then read instead, and the summary is used if that fails.
        """
        by_title: dict[str, list[str]] = {}
        for link in links:
            if link.text:
                by_title.setdefault(norm_title(link.text), []).append(link.url)
        raws, summaries = [], {}
        for posting in postings:
            targets = by_title.get(norm_title(str(posting.get("title") or "-"))) if not posting.get("url") else None
            if targets:
                summaries[targets.pop(0)] = posting  # jobs with the same title are listed in the same order
            elif raw := self._raw(posting, url, company):
                if len(postings) > 1 and raw.external_id == url:  # several jobs at one address
                    raw.external_id = f"{url[:400]}#{stable_hash([raw.title, raw.location])[:16]}"
                raws.append(raw)
        return raws, summaries

    @staticmethod
    def _raw(posting: dict, url: str, company: str) -> RawJob | None:
        return raw_from_posting(posting if posting.get("hiringOrganization") else posting | {"hiringOrganization": {"name": company}}, url)

    async def fetch_job_details(self, raw: RawJob) -> RawJob:
        board = self._boards.get(raw.external_id)
        return await board.fetch_job_details(raw) if board else raw

    def normalize_job(self, raw: RawJob):
        board = self._boards.get(raw.external_id)
        return board.normalize_job(raw) if board else normalize_posting(self.info.key, raw)
