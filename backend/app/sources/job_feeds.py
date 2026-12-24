"""Job boards that publish an open API or feed for everyone to read."""
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from lxml import etree

from app.schemas.jobs_internal import RawJob, SearchQuery
from app.services.crawling.fetcher import FetchError
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime
from app.utils.taxonomy import role_family


async def read_feed(adapter: SourceAdapter, url: str) -> list[dict[str, str]]:
    """The entries of an RSS or Atom feed, as {element name: text}. Links in attributes are read as well."""
    page = await adapter.fetcher.get(url, cache_ttl=adapter.info.cache_ttl, min_interval=adapter.info.min_interval)
    try:
        root = etree.fromstring(page.body, etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True))
    except etree.XMLSyntaxError:
        root = None
    if root is None:
        raise FetchError(f"{adapter.info.name} returned an unreadable feed")
    entries = []
    for node in root.iter("{*}item", "{*}entry"):
        entry: dict[str, str] = {}
        for child in node:
            if isinstance(child.tag, str):
                entry.setdefault(etree.QName(child).localname, (child.text or "").strip() or child.get("href", ""))
        if entry.get("title") and entry.get("link"):
            entries.append(entry)
    return entries


def feed_date(value: str | None) -> datetime | None:
    try:
        parsed = parsedate_to_datetime(value or "")
    except (ValueError, TypeError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def markdown_to_html(text: str) -> str:
    """Only what job descriptions use: headings, bold and lists. The result is reduced to plain text afterwards."""
    text = text.replace("&", "&amp;").replace("<", "&lt;")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if match := re.fullmatch(r"#{1,6}\s+(.*)|\*\*([^*]+)\*\*:?", line):
            lines.append(f"<h3>{(match[1] or match[2]).replace('*', '')}</h3>")
        elif match := re.fullmatch(r"[-*•]\s+(.*)", line):
            lines.append(f"<li>{match[1]}</li>")
        elif line:
            lines.append(f"<p>{line}</p>")
    return re.sub(r"\*\*|__|\\(?=[-.&!()+*])", "", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", "\n".join(lines)))


@register
class FourDayWeek(SourceAdapter):
    info = SourceInfo(
        key="fourdayweek", name="4 Day Week", homepage="https://4dayweek.io", kind="api", min_interval=1.1,
        access_notes="Free public API, no key needed, at most 60 requests a minute. Asks for a link back to 4dayweek.io. Lists employers "
                     "with a good work-life balance, not only four-day weeks.")
    CATEGORIES = {
        "ml": "engineering,data", "data_engineering": "engineering,data", "data_science": "engineering,data", "data_analysis": "data,operations",
        "backend": "engineering,data", "software": "engineering,data", "fullstack": "engineering", "frontend": "engineering,design", "mobile": "engineering",
        "qa": "engineering", "engineering_manager": "engineering", "sales_engineer": "engineering,sales,customer-success", "devops": "devops,engineering",
        "security": "security,engineering", "design": "design,product", "product_manager": "product", "marketing": "marketing,content",
        "content": "content,marketing", "sales": "sales", "customer_success": "customer-success", "hr": "hr", "finance": "finance", "legal": "legal",
    }
    LEVELS = {"entry": "junior", "mid": "mid", "senior": "senior", "lead": "lead", "executive": "executive"}

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        params = {"limit": 100}
        if category := self.CATEGORIES.get(role_family(query.role) or ""):
            params["category"] = category
        if query.posted_within_days:
            params["posted_after"] = query.posted_within_days
        # A full page holds 100 jobs, so a few more pages than usual cover a whole country.
        for country in list(query.countries)[:3] or [None]:
            for page in range(1, self.settings.crawl_max_pages * 3 + 1):
                where = {"country": country} if country else {}
                try:
                    data = await self.get_json("https://4dayweek.io/api/v2/jobs", params=params | where | {"page": page})
                except FetchError as exc:
                    if page == 1:
                        raise
                    self.warnings.append(f"Page {page}: {exc}")
                    break
                for item in data.get("data", []):
                    yield RawJob(item["id"], item["url"], item, item["title"], self._location(item, country), item.get("work_arrangement") == "remote" or None)
                if not data.get("has_more"):
                    break

    @staticmethod
    def _location(item: dict, searched: str | None = None) -> str | None:
        places = [", ".join(v for v in (p.get("city"), p.get("country")) if v) for p in item.get("locations") or []]
        if searched and not any(searched in p for p in places):
            item["_open_to"] = searched  # the API matched this country, although the listing does not name it
        return "; ".join(dict.fromkeys([*filter(None, places), *filter(None, [item.get("_open_to")])])) or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        pay = {k: p[k] / 100 for k in ("salary_min", "salary_max") if p.get(k)}  # given in cents
        company = p.get("company") or {}
        mode = p.get("work_arrangement")
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=company.get("name"),
            description_html=markdown_to_html(p.get("description") or ""), location=self._location(p), mode=mode if mode in ("remote", "hybrid", "onsite") else None,
            employment={"permanent": "Full-time", "contract": "Contract"}.get(p.get("contract_type")), seniority=self.LEVELS.get(p.get("level")),
            tags=[t["name"] for key in ("stack", "tools", "skills") for t in p.get(key) or []], category=p.get("role") or p.get("category"),
            currency=p.get("salary_currency"), period=p.get("salary_period"), posted_at=to_datetime(p.get("posted_at")),
            expires_at=to_datetime(p.get("expires_at")), company_logo=company.get("logo_url"), company_url=company.get("website"), **pay)


@register
class WorkingNomads(SourceAdapter):
    info = SourceInfo(
        key="workingnomads", name="Working Nomads", homepage="https://www.workingnomads.com", kind="api", min_interval=2,
        access_notes="Public API linked from its website, with the most recent remote jobs. Listings link back to Working Nomads.")

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        for item in await self.get_json("https://www.workingnomads.com/api/exposed_jobs/"):
            yield RawJob(item["url"], item["url"], item, item["title"], item.get("location"), True)

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p.get("company_name"),
            description_html=p.get("description"), location=p.get("location") or None, remote=True, tags=(p.get("tags") or "").split(","),
            category=p.get("category_name"), posted_at=to_datetime(p.get("pub_date")))


@register
class RealWorkFromAnywhere(SourceAdapter):
    info = SourceInfo(
        key="realworkfromanywhere", name="Real Work From Anywhere", homepage="https://www.realworkfromanywhere.com", kind="feed", min_interval=2,
        access_notes="Free public RSS feed. Lists only jobs that its editors describe as open to people anywhere.")

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        for item in await read_feed(self, "https://www.realworkfromanywhere.com/rss.xml"):
            yield RawJob(item["link"], item["link"], item, self._title(item), "Worldwide", True)

    @staticmethod
    def _title(item: dict) -> str:
        return item["title"].removesuffix(f" at {item.get('author')}")

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=self._title(p), company=p.get("author"),
            description_html=p.get("description"), location="Worldwide", remote=True, posted_at=feed_date(p.get("pubDate")), company_logo=p.get("enclosure") or None)


@register
class Hasjob(SourceAdapter):
    info = SourceInfo(
        key="hasjob", name="Hasjob", homepage="https://hasjob.co", kind="feed", min_interval=2,
        access_notes="Public feed of the Indian start-up job board run by the Hasgeek community.")

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        for item in await read_feed(self, "https://hasjob.co/feed"):
            yield RawJob(item["link"], item["link"], item, item["title"], item.get("location"), self._remote(item))

    @staticmethod
    def _remote(item: dict) -> bool | None:
        return bool(re.search(r"\b(anywhere|remote)\b", item.get("location", ""), re.I)) or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        # The text starts with a block that names the employer: logo, <strong><a>company</a></strong>, location.
        head = re.search(r"<strong>\s*(?:<a[^>]*>)?(.*?)(?:</a>)?\s*</strong>", p.get("content", ""), re.S)
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=head and head[1],
            description_html=re.sub(r"^\s*<p>.*?</p>", "", p.get("content", ""), count=1, flags=re.S), location=p.get("location") or None,
            remote=self._remote(p), posted_at=to_datetime(p.get("published")))


@register
class PythonJobs(SourceAdapter):
    info = SourceInfo(
        key="pythonorg", name="Python.org jobs", homepage="https://www.python.org/jobs/", kind="feed", min_interval=2,
        access_notes="Public RSS feed of the Python Software Foundation's community job board.")
    _LEGAL_FORM = re.compile(r"^(inc|llc|ltd|limited|gmbh|corp|co|pvt|s\.?a|plc|b\.?v)\b[. ]*", re.I)

    async def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        for item in await read_feed(self, "https://www.python.org/jobs/feed/rss/"):
            title, company = self._split(item["title"])
            location, _, text = item.get("description", "").partition("\n")
            payload = {"title": title, "company": company, "location": location.strip(), "text": text}
            yield RawJob(item["link"], item["link"], payload, title, payload["location"] or None, "remote" in location.lower() or None)

    @classmethod
    def _split(cls, text: str) -> tuple[str, str]:
        """“Backend Engineer, Data, Acme, Inc.” → title and company."""
        title, _, company = text.rpartition(", ")
        if cls._LEGAL_FORM.match(company) and ", " in title:
            title, _, name = title.rpartition(", ")
            company = f"{name}, {company}"
        return title, company

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p["company"],
                         description_html=p["text"], location=p["location"] or None, remote=raw.remote)
