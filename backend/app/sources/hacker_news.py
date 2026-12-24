import re

from app.schemas.jobs_internal import RawJob, SearchQuery
from app.services.crawling.fetcher import FetchError
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime
from app.utils.taxonomy import parse_place, role_family
from app.utils.text import html_to_text


@register
class HackerNewsHiring(SourceAdapter):
    """Monthly "Who is hiring?" thread. Only posts using the usual "Company | Role | Location" first line are read."""

    info = SourceInfo(
        key="hackernews", name="Hacker News: Who is hiring?", homepage="https://news.ycombinator.com", kind="api", min_interval=1,
        access_notes="Public Hacker News Search API by Algolia. Posts are free text, so fields are often unknown.")
    API = "https://hn.algolia.com/api/v1"

    async def search_jobs(self, query: SearchQuery):
        stories = await self.get_json(f"{self.API}/search_by_date", params={"tags": "story,author_whoishiring", "hitsPerPage": 10}, cache_ttl=21600)
        story = next((h for h in stories.get("hits", []) if "who is hiring" in h.get("title", "").lower()), None)
        if story is None:
            raise FetchError("No current “Who is hiring?” thread was found")
        for page in range(self.settings.crawl_max_pages):
            data = await self.get_json(f"{self.API}/search", params={"tags": f"comment,story_{story['objectID']}", "hitsPerPage": 100, "page": page})
            for hit in data.get("hits", []):
                if str(hit.get("parent_id")) != story["objectID"]:  # replies are not job posts
                    continue
                header = self.parse_header(hit.get("comment_text") or "")
                if header:
                    payload = {k: hit.get(k) for k in ("objectID", "comment_text", "created_at", "author")} | header
                    url = f"https://news.ycombinator.com/item?id={hit['objectID']}"
                    yield RawJob(hit["objectID"], url, payload, header["title"], header["location"])
            if page + 1 >= data.get("nbPages", 0):
                return

    @staticmethod
    def parse_header(comment: str) -> dict | None:
        text = html_to_text(comment)
        parts = [p.strip() for p in text.split("\n", 1)[0].split("|") if p.strip()]
        if len(parts) < 3 or len(parts[0]) > 80:
            return None
        rest = parts[1:]
        title = next((p for p in rest if role_family(p) and len(p) <= 150), None)
        if title is None:
            return None
        location = next((p for p in rest if p != title and (parse_place(p).countries or parse_place(p).worldwide)), None)
        remote = next((p for p in rest if p != title and re.search(r"remote|hybrid|on-?site", p, re.I)), None)
        company = re.sub(r"\s*\(?https?://\S+\)?", "", parts[0]).strip(" -–(")
        if not company:
            return None
        return {"company": company, "title": title, "location": "; ".join(dict.fromkeys(p for p in (location, remote) if p)) or None,
                "header": " | ".join(parts)}

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"], company=p["company"],
            description_html=p["comment_text"], location=p["location"], employment=p["header"], posted_at=to_datetime(p.get("created_at")))
