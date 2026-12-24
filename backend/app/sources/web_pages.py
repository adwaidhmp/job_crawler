"""Job pages on the open web, read through the schema.org JobPosting data that employers publish for job search engines."""
import contextlib
import json
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from app.core.logging import log
from app.schemas.jobs_internal import RawJob, SearchQuery, SourceStatus
from app.services.crawling.fetcher import FetchError
from app.services.crawling.safety import UnsafeUrlError, is_prohibited_domain, validate_url
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime, to_period
from app.utils.text import is_http_url, stable_hash

JOB_LINK = re.compile(r"job|career|position|opening|vacanc|opportunit|join-?us|requisition", re.I)
SKIP_LINK = re.compile(r"\.(pdf|docx?|png|jpe?g|gif|svg|zip|mp4)$|/(login|signin|signup|register|apply|privacy|terms|blog|news)\b", re.I)


def job_postings(page: str) -> list[dict]:
    """All JobPosting objects embedded in a page as JSON-LD."""
    found: list[dict] = []

    def walk(node) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(node)
            else:
                walk(node.get("@graph") or node.get("itemListElement") or node.get("item") or [])

    for script in BeautifulSoup(page, "lxml").find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(script.string or "", strict=False))
        except ValueError:
            continue
    return found


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _text(value) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value")
    return str(value).strip() if value else None


def _location(posting: dict) -> str | None:
    places = posting.get("jobLocation") or []
    names = []
    for place in places if isinstance(places, list) else [places]:
        address = place.get("address") if isinstance(place, dict) else place
        if isinstance(address, dict):
            names.append(", ".join(t for t in (_text(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")) if t))
        elif address:
            names.append(str(address))
    return "; ".join(dict.fromkeys(n for n in names if n)) or None


def raw_from_posting(posting: dict, page_url: str) -> RawJob | None:
    title = _text(posting.get("title"))
    if not title:
        return None
    declared = _text(posting.get("url"))
    # Only trust a declared URL on the same site as the page that declares it.
    url = declared if is_http_url(declared) and urlsplit(declared).hostname == urlsplit(page_url).hostname else page_url
    identifier = posting.get("identifier")
    value = identifier.get("value") if isinstance(identifier, dict) else identifier
    external = f"{urlsplit(page_url).hostname}:{value}" if value else url
    if len(external) > 500:
        external = stable_hash(external)
    remote = "TELECOMMUTE" in str(posting.get("jobLocationType") or "").upper()
    applicant = posting.get("applicantLocationRequirements") or []
    names = [_text(a) for a in (applicant if isinstance(applicant, list) else [applicant])]
    location = _location(posting) or ", ".join(n for n in names if n) or None
    payload = posting | {"_restrictions": [n for n in names if n], "_location": location}
    return RawJob(external, url, payload, title, ", ".join(payload["_restrictions"]) or location, remote or None)


def normalize_posting(source_key: str, raw: RawJob):
    p = raw.payload
    salary = p.get("baseSalary") if isinstance(p.get("baseSalary"), dict) else {}
    amount = salary.get("value") if isinstance(salary.get("value"), dict) else {"value": salary.get("value")}
    organisation = _first(p.get("hiringOrganization"))
    organisation = organisation if isinstance(organisation, dict) else {"name": organisation}
    types = p.get("employmentType")
    return build_job(
        source_key=source_key, external_id=raw.external_id, url=raw.url, title=raw.title, company=_text(organisation.get("name")),
        description_html=_text(p.get("description")), location=p.get("_location"), remote=raw.remote, restrictions=p.get("_restrictions") or None,
        employment="; ".join(types) if isinstance(types, list) else types, salary_min=amount.get("minValue") or amount.get("value"),
        salary_max=amount.get("maxValue") or amount.get("value"), currency=_text(salary.get("currency") or p.get("salaryCurrency")),
        period=to_period(amount.get("unitText") or salary.get("unitText")), category=(_text(p.get("industry")) or "")[:200] or None,
        company_url=_text(organisation.get("sameAs")), posted_at=to_datetime(p.get("datePosted")), expires_at=to_datetime(p.get("validThrough")))


@register
class CareerPages(SourceAdapter):
    info = SourceInfo(
        key="career_pages", name="Company career pages", homepage="https://schema.org/JobPosting", kind="career_pages",
        access_notes="Career pages listed in CAREER_PAGE_URLS, crawled with Scrapy within the same site. robots.txt is always obeyed.")

    def get_source_status(self) -> SourceStatus:
        status = super().get_source_status()
        if status.available and not self.settings.career_page_urls:
            return SourceStatus(False, "No career pages configured (CAREER_PAGE_URLS)")
        return status

    async def search_jobs(self, query: SearchQuery):
        from app.services.crawling.spider_runner import run_spider
        seeds = []
        for url in self.settings.career_page_urls:
            try:
                seeds.append(validate_url(url))
            except UnsafeUrlError as exc:
                self.warnings.append(f"{urlsplit(url).hostname or 'Invalid URL'}: {exc}")
        if not seeds:
            raise FetchError("None of the configured career pages may be crawled")
        found = 0
        async with contextlib.aclosing(run_spider(seeds, self.settings)) as items:
            async for item in items:
                if item.get("warning"):
                    self.warnings.append(item["warning"])
                    continue
                raw = raw_from_posting(item["posting"], item["page_url"])
                if raw:
                    found += 1
                    yield raw
        if not found:
            self.warnings.append("No structured job postings were found on the configured pages")

    def normalize_job(self, raw: RawJob):
        return normalize_posting(self.info.key, raw)


@register
class WebSearch(SourceAdapter):
    info = SourceInfo(
        key="web_search", name="Web search discovery", homepage="https://brave.com/search/api/", kind="search_api",
        credentials=("BRAVE_SEARCH_API_KEY",), min_interval=1.1,
        access_notes="Finds job pages with the official Brave Search API, then reads only pages whose robots.txt allows it. "
                     "Sites that forbid automated access (LinkedIn, Indeed, Naukri and others) are never opened.")

    async def search_jobs(self, query: SearchQuery):
        headers = {"X-Subscription-Token": self.settings.brave_search_api_key.get_secret_value(), "Accept": "application/json"}
        place = " ".join(query.countries[:1]) or "remote"
        urls: dict[str, None] = {}
        for title in query.titles[:3]:
            params = {"q": f'"{title}" job {place} apply', "count": 20, "freshness": "pm"}
            data = await self.get_json("https://api.search.brave.com/res/v1/web/search", params=params, headers=headers)
            for result in (data.get("web") or {}).get("results", []):
                if is_http_url(result.get("url")) and not is_prohibited_domain(result["url"]):
                    urls[result["url"]] = None
        blocked = failed = 0
        for url in urls:
            try:
                if not await self.fetcher.robots_allowed(url):
                    blocked += 1
                    continue
                page = await self.fetcher.get(url, cache_ttl=86400, min_interval=2)
            except (FetchError, UnsafeUrlError) as exc:
                failed += 1
                log.info("web_page_skipped", host=urlsplit(url).hostname, reason=str(exc))
                continue
            for posting in job_postings(page.text):
                raw = raw_from_posting(posting, page.url)
                if raw:
                    yield raw
        if blocked:
            self.warnings.append(f"{blocked} pages were skipped because robots.txt disallows them")
        if failed:
            self.warnings.append(f"{failed} pages could not be opened")

    def normalize_job(self, raw: RawJob):
        return normalize_posting(self.info.key, raw)
