"""Remote job boards with public, documented JSON APIs or RSS feeds."""
import re
from datetime import UTC
from email.utils import parsedate_to_datetime

from lxml import etree

from app.schemas.jobs_internal import RawJob, SearchQuery
from app.services.crawling.fetcher import FetchError
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime, to_period


@register
class RemoteOK(SourceAdapter):
    info = SourceInfo(
        key="remoteok", name="Remote OK", homepage="https://remoteok.com", kind="api", min_interval=2,
        access_notes="Public API. Requires a followed link back and naming Remote OK as the source; its logo may not be used.")

    async def search_jobs(self, query: SearchQuery):
        for item in await self.get_json("https://remoteok.com/api"):
            if item.get("id") and item.get("position"):  # the first element is a legal notice
                yield RawJob(str(item["id"]), item["url"], item, item["position"], item.get("location"), True)

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        location = p.get("location") or None
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, apply_url=p.get("apply_url"), title=p["position"],
            company=p.get("company"), description_html=p.get("description"), location=location, remote=True, tags=p.get("tags"),
            salary_min=p.get("salary_min"), salary_max=p.get("salary_max"), currency="USD", period="year",
            posted_at=to_datetime(p.get("epoch") or p.get("date")), company_logo=p.get("company_logo") or None)


@register
class Remotive(SourceAdapter):
    info = SourceInfo(
        key="remotive", name="Remotive", homepage="https://remotive.com", kind="api", cache_ttl=6 * 3600, min_interval=5,
        access_notes="Public API, at most 4 requests a day (cached for 6 hours). Requires a link back and attribution, and forbids "
                     "re-posting to other job sites or gating its listings behind an e-mail sign-up. Listings are delayed by 24 hours.")

    async def search_jobs(self, query: SearchQuery):
        data = await self.get_json("https://remotive.com/api/remote-jobs")
        for item in data.get("jobs", []):
            yield RawJob(str(item["id"]), item["url"], item, item["title"], item.get("candidate_required_location"), True)

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p.get("company_name"),
            description_html=p.get("description"), location=p.get("candidate_required_location") or None, remote=True,
            employment=p.get("job_type"), tags=p.get("tags"), category=p.get("category"), posted_at=to_datetime(p.get("publication_date")),
            company_logo=p.get("company_logo"))


@register
class Arbeitnow(SourceAdapter):
    info = SourceInfo(
        key="arbeitnow", name="Arbeitnow", homepage="https://www.arbeitnow.com", kind="api", min_interval=2,
        access_notes="Free public API, updated hourly. Asks for a link back; commercial use needs an agreement with Arbeitnow.")

    async def search_jobs(self, query: SearchQuery):
        for page in range(1, self.settings.crawl_max_pages + 1):
            try:
                data = await self.get_json("https://www.arbeitnow.com/api/job-board-api", params={"page": page})
            except FetchError as exc:
                if page == 1:
                    raise
                self.warnings.append(f"Stopped at page {page}: {exc}")
                return
            for item in data.get("data", []):
                yield RawJob(item["slug"], item["url"], item, item["title"], item.get("location"), item.get("remote"))
            if not data.get("links", {}).get("next"):
                return

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        types = "; ".join(p.get("job_types") or [])
        mode = None
        if p.get("remote") is False:  # the source says it is not remote; the text may still offer a hybrid arrangement
            mode = "hybrid" if re.search(r"hybrid|home.?office|mobiles arbeiten", p.get("description") or "", re.I) else "onsite"
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p.get("company_name"),
            description_html=p.get("description"), location=p.get("location") or None, remote=p.get("remote") or None, mode=mode, employment=types,
            tags=p.get("tags"), category=", ".join(p.get("tags") or [])[:200] or None, posted_at=to_datetime(p.get("created_at")))


@register
class Himalayas(SourceAdapter):
    info = SourceInfo(
        key="himalayas", name="Himalayas", homepage="https://himalayas.app", kind="api", min_interval=1.5,
        access_notes="Public API, no key needed. Apply links must stay unchanged, with a visible link back; no re-syndication.")

    async def search_jobs(self, query: SearchQuery):
        countries = list(query.countries)[:2] or [None]
        for title in query.titles[:3]:
            for country in countries:
                for page in range(1, self.settings.crawl_max_pages + 1):
                    params = {"q": title, "page": page} | ({"country": country} if country else {"worldwide": "true"})
                    try:
                        jobs = (await self.get_json("https://himalayas.app/jobs/api/search", params=params)).get("jobs", [])
                    except FetchError as exc:
                        if page == 1 and title == query.titles[0]:
                            raise
                        self.warnings.append(f"“{title}” page {page}: {exc}")
                        break
                    if not jobs:
                        break
                    for item in jobs:
                        places = item.get("locationRestrictions") or []
                        yield RawJob(item["guid"], item["guid"], item, item["title"], ", ".join(places) or "Worldwide", True)

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        levels = " ".join(p.get("seniority") or []).lower()
        seniority = "junior" if levels == "entry-level" else {"mid-level": "mid", "senior": "senior", "executive": "executive"}.get(levels)
        places = p.get("locationRestrictions") or []
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, apply_url=p.get("applicationLink"), title=p["title"],
            company=p.get("companyName"), description_html=p.get("description"), location=", ".join(places) or "Worldwide", remote=True,
            restrictions=places or None, worldwide=not places, employment=p.get("employmentType"), seniority=seniority,
            salary_min=p.get("minSalary"), salary_max=p.get("maxSalary"), currency=p.get("currency"),
            period=to_period(p.get("salaryPeriod") or "annual"), category=", ".join(p.get("parentCategories") or [])[:200] or None,
            company_logo=p.get("companyLogo"), posted_at=to_datetime(p.get("pubDate")), expires_at=to_datetime(p.get("expiryDate")))

    async def check_open(self, external_id: str) -> bool | None:
        match = re.fullmatch(r"https://himalayas\.app/(companies/[\w.-]+/jobs/[\w.-]+)", external_id)
        if not match:
            return None
        return await _open_unless_gone(self, f"https://himalayas.app/jobs/api/{match.group(1)}")


@register
class Jobicy(SourceAdapter):
    info = SourceInfo(
        key="jobicy", name="Jobicy", homepage="https://jobicy.com", kind="api", min_interval=2,
        access_notes="Public API with listings from the last 7 days. Requires credit and unchanged links to the Jobicy listing.")

    async def search_jobs(self, query: SearchQuery):
        # Keyword filter: the main skill when there is one, otherwise the role itself.
        for tag in dict.fromkeys([(query.skills or (query.role,))[0], query.role]):
            cursor = None
            for _ in range(self.settings.crawl_max_pages):
                params = {"count": 100, "tag": tag} | ({"cursor": cursor} if cursor else {})
                try:
                    data = await self.get_json("https://jobicy.com/api/jobs", params=params)
                except FetchError as exc:
                    if exc.status == 404:  # documented answer for "nothing matched"
                        break
                    raise
                for item in data.get("jobs", []):
                    yield RawJob(str(item["id"]), item["url"], item, item["jobTitle"], item.get("jobGeo"), True)
                cursor = data.get("nextCursor")
                if not data.get("hasMore") or not cursor:
                    break

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["jobTitle"], company=p.get("companyName"),
            description_html=p.get("jobDescription"), location=p.get("jobGeo") or None, remote=True, employment="; ".join(p.get("jobType") or []),
            salary_min=p.get("salaryMin"), salary_max=p.get("salaryMax"), currency=p.get("salaryCurrency"), period=to_period(p.get("salaryPeriod")),
            category=", ".join(p.get("jobIndustry") or [])[:200] or None, company_logo=p.get("companyLogo"),
            posted_at=to_datetime(p.get("pubDate")), expires_at=to_datetime(p.get("expiryDate")))


@register
class WeWorkRemotely(SourceAdapter):
    info = SourceInfo(
        key="weworkremotely", name="We Work Remotely", homepage="https://weworkremotely.com", kind="feed", min_interval=2,
        access_notes="Public RSS feeds (allowed by robots.txt). Listings link back to We Work Remotely.")
    FEEDS = {
        "remote-back-end-programming-jobs": {"backend", "software", "fullstack", "data_engineering", "ml", "data_science"},
        "remote-full-stack-programming-jobs": {"backend", "software", "fullstack", "frontend"},
        "remote-front-end-programming-jobs": {"frontend", "fullstack", "software", "mobile"},
        "remote-devops-sysadmin-jobs": {"devops", "security"}, "remote-design-jobs": {"design"},
        "remote-product-jobs": {"product_manager", "project_manager", "business_analysis"},
        "remote-customer-support-jobs": {"support", "customer_success"}, "remote-sales-and-marketing-jobs": {"sales", "marketing", "content"},
        "remote-management-and-finance-jobs": {"finance", "operations", "hr", "project_manager", "engineering_manager"},
        "all-other-remote-jobs": set(),
    }

    async def search_jobs(self, query: SearchQuery):
        from app.utils.taxonomy import role_family
        family = role_family(query.role)
        feeds = [f for f, families in self.FEEDS.items() if family in families] or ["all-other-remote-jobs"]
        failures = []
        for feed in feeds:
            try:
                fetched = await self.fetcher.get(f"https://weworkremotely.com/categories/{feed}.rss", cache_ttl=self.info.cache_ttl,
                                                 min_interval=self.info.min_interval)
                root = etree.fromstring(fetched.body, etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
                if root is None:
                    raise FetchError("weworkremotely.com returned an unreadable feed")
            except (FetchError, etree.XMLSyntaxError) as exc:
                failures.append(f"{feed}: {exc}")
                continue
            for item in root.iter("item"):
                p = {child.tag: (child.text or "").strip() for child in item if isinstance(child.tag, str) and "}" not in child.tag}
                if p.get("link") and p.get("title"):
                    yield RawJob(p.get("guid") or p["link"], p["link"], p, p["title"].partition(":")[2].strip() or p["title"], p.get("region"), True)
        if len(failures) == len(feeds):
            raise FetchError("; ".join(failures))
        self.warnings += failures

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        company, _, title = p["title"].partition(":")
        if not title.strip():
            return None
        try:
            posted = parsedate_to_datetime(p["pubDate"])
            posted = posted if posted.tzinfo else posted.replace(tzinfo=UTC)
        except (KeyError, ValueError, TypeError):
            posted = None
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=title, company=company, description_html=p.get("description"),
            location=p.get("region") or None, remote=True, employment=p.get("type"), tags=[p["skills"]] if p.get("skills") else None,
            category=p.get("category"), posted_at=posted, expires_at=to_datetime(p.get("expires_at")))


async def _open_unless_gone(adapter: SourceAdapter, url: str, **kwargs) -> bool | None:
    """404 and 410 mean closed; any other failure tells us nothing."""
    try:
        await adapter.fetcher.get(url, min_interval=adapter.info.min_interval, **kwargs)
        return True
    except FetchError as exc:
        return False if exc.status in (404, 410) else None
