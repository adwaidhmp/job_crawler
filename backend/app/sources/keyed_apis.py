"""Aggregators whose official APIs need free credentials. They are skipped, and say so, until those are set."""
from app.schemas.jobs_internal import RawJob, SearchQuery
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime
from app.utils.text import html_to_text

ADZUNA_COUNTRIES = {
    "India": ("in", "INR"), "United States": ("us", "USD"), "United Kingdom": ("gb", "GBP"), "Canada": ("ca", "CAD"), "Germany": ("de", "EUR"),
    "France": ("fr", "EUR"), "Australia": ("au", "AUD"), "Netherlands": ("nl", "EUR"), "Singapore": ("sg", "SGD"), "Poland": ("pl", "PLN"),
    "Spain": ("es", "EUR"), "Italy": ("it", "EUR"), "Austria": ("at", "EUR"), "Switzerland": ("ch", "CHF"), "Brazil": ("br", "BRL"),
    "Mexico": ("mx", "MXN"), "New Zealand": ("nz", "NZD"), "South Africa": ("za", "ZAR"), "Belgium": ("be", "EUR"),
}
_CURRENCY = dict(ADZUNA_COUNTRIES.values())


@register
class Adzuna(SourceAdapter):
    info = SourceInfo(
        key="adzuna", name="Adzuna", homepage="https://www.adzuna.com", kind="api", credentials=("ADZUNA_APP_ID", "ADZUNA_APP_KEY"), min_interval=2.5,
        access_notes="Official API with a free key from developer.adzuna.com. Descriptions are excerpts.")

    async def search_jobs(self, query: SearchQuery):
        codes = [ADZUNA_COUNTRIES[c][0] for c in query.countries if c in ADZUNA_COUNTRIES] or [self.settings.adzuna_country.lower()]
        for code in codes[:3]:
            for title in query.titles[:2]:
                for page in range(1, min(self.settings.crawl_max_pages, 3) + 1):
                    params = {"app_id": self.settings.adzuna_app_id, "app_key": self.settings.adzuna_app_key.get_secret_value(),
                              "what": title, "results_per_page": 50, "content-type": "application/json"}
                    if query.posted_within_days:
                        params["max_days_old"] = query.posted_within_days
                    results = (await self.get_json(f"https://api.adzuna.com/v1/api/jobs/{code}/search/{page}", params=params)).get("results", [])
                    for item in results:
                        item["_country"] = code
                        yield RawJob(str(item["id"]), item["redirect_url"], item, html_to_text(item["title"]), self._location(item))
                    if len(results) < 50:
                        break

    @staticmethod
    def _location(item: dict) -> str | None:
        loc = item.get("location") or {}
        return ", ".join(dict.fromkeys([loc.get("display_name") or "", *(loc.get("area") or [])[:1]])).strip(", ") or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        predicted = str(p.get("salary_is_predicted")) == "1"  # Adzuna's own estimate, not a disclosed salary
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=(p.get("company") or {}).get("display_name"),
            description_html=p.get("description"), location=self._location(p), employment=f"{p.get('contract_time') or ''} {p.get('contract_type') or ''}",
            salary_min=None if predicted else p.get("salary_min"), salary_max=None if predicted else p.get("salary_max"),
            currency=_CURRENCY.get(p.get("_country")), period="year", category=(p.get("category") or {}).get("label"), posted_at=to_datetime(p.get("created")))


@register
class Jooble(SourceAdapter):
    info = SourceInfo(
        key="jooble", name="Jooble", homepage="https://jooble.org", kind="api", credentials=("JOOBLE_API_KEY",), min_interval=2,
        access_notes="Official API with a key from jooble.org/api/about. Descriptions are excerpts.")

    async def search_jobs(self, query: SearchQuery):
        url = f"https://jooble.org/api/{self.settings.jooble_api_key.get_secret_value()}"
        for place in list(query.countries[:2]) or [""]:
            for title in query.titles[:2]:
                for page in range(1, min(self.settings.crawl_max_pages, 3) + 1):
                    body = {"keywords": title, "location": place, "page": str(page)}
                    fetched = await self.fetcher.request("POST", url, json_body=body, cache_ttl=self.info.cache_ttl, min_interval=self.info.min_interval)
                    jobs = fetched.json().get("jobs", [])
                    for item in jobs:
                        location = item.get("location") or ""
                        if place and place.lower() not in location.lower():
                            location = f"{location}, {place}".strip(", ")
                        item["_location"] = location or None
                        yield RawJob(str(item["id"]), item["link"], item, item["title"], item["_location"])
                    if not jobs:
                        break

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p.get("company"),
            description_html=p.get("snippet"), location=p.get("_location"), employment=p.get("type"), posted_at=to_datetime(p.get("updated")))
