"""Public company career boards hosted by applicant tracking systems, through their published job-board APIs."""
import asyncio
import re

from app.schemas.jobs_internal import RawJob, SearchQuery, SourceStatus
from app.services.crawling.fetcher import FetchError
from app.sources.base import SourceAdapter, SourceInfo, build_job, register, to_datetime, to_period
from app.sources.remote_feeds import _open_unless_gone
from app.utils.text import html_to_text


class CompanyBoards(SourceAdapter):
    """Reads one board per configured company. A missing board is reported but does not stop the others."""

    setting: str
    board_concurrency = 6  # boards read at once; the rate limit of the platform still applies

    @property
    def boards(self) -> list[str]:
        return [b for b in getattr(self.settings, self.setting) if re.fullmatch(r"[\w.-]+", b)]

    def get_source_status(self) -> SourceStatus:
        status = super().get_source_status()
        if status.available and not self.boards:
            return SourceStatus(False, f"No companies configured ({self.setting.upper()})")
        return status

    async def search_jobs(self, query: SearchQuery):
        failures = []
        for start in range(0, len(self.boards), self.board_concurrency):
            group = self.boards[start:start + self.board_concurrency]
            for board, found in zip(group, await asyncio.gather(*map(self._read_board, group)), strict=True):
                if isinstance(found, str):
                    failures.append(f"{board}: {found}")
                    continue
                for raw in found:
                    yield raw
        if len(failures) == len(self.boards):
            raise FetchError(f"None of the {len(failures)} company boards could be read ({failures[0]})")
        self.warnings += failures

    async def _read_board(self, board: str) -> list[RawJob] | str:
        """The board's listings, or why they could not be read."""
        try:
            return self.listings(board, await self.get_json(self.board_url(board)))
        except FetchError as exc:
            return str(exc)
        except (KeyError, TypeError, AttributeError, ValueError):
            return "unexpected data"

    def board_url(self, board: str) -> str:
        raise NotImplementedError

    def listings(self, board: str, data) -> list[RawJob]:
        raise NotImplementedError

    @staticmethod
    def company_name(board: str) -> str:
        return COMPANY_NAMES.get(board) or board.removesuffix(".com").replace("-", " ").replace("_", " ").title()


COMPANY_NAMES = {
    "openai": "OpenAI", "fampay": "FamPay", "cred": "CRED", "jumpcloud": "JumpCloud", "gohighlevel": "HighLevel", "hevodata": "Hevo Data",
    "crypto": "Crypto.com", "elevenlabs": "ElevenLabs", "posthog": "PostHog", "n8n": "n8n", "sarvam": "Sarvam AI", "mindtickle": "MindTickle",
    "razorpaysoftwareprivatelimited": "Razorpay", "levelai": "Level AI", "level-ai": "Level AI", "moonpay": "MoonPay", "pocketfm": "Pocket FM", "fly": "Fly.io",
    "offchainlabs": "Offchain Labs", "signoz": "SigNoz", "spotdraft": "SpotDraft", "smallest": "Smallest AI", "gigaml": "Giga", "clickhouse": "ClickHouse",
    "uipath": "UiPath", "apollo": "Apollo.io", "hackerone": "HackerOne",
}


@register
class Greenhouse(CompanyBoards):
    info = SourceInfo(
        key="greenhouse", name="Greenhouse company boards", homepage="https://www.greenhouse.com", kind="company_boards", min_interval=0.2,
        access_notes="Greenhouse's public Job Board API, which companies use to publish their own openings.")
    setting = "greenhouse_boards"
    detail_concurrency = 6

    def board_url(self, board):
        return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"

    def listings(self, board, data):
        return [RawJob(f"{board}:{j['id']}", j["absolute_url"], j | {"_board": board}, j["title"], (j.get("location") or {}).get("name"))
                for j in data.get("jobs", [])]

    async def fetch_job_details(self, raw: RawJob) -> RawJob:
        board, _, job_id = raw.external_id.partition(":")
        # The version in the URL's cache key changes when the job is edited, so unchanged jobs are not fetched again.
        detail = await self.get_json(f"{self.board_url(board)}/{job_id}", params={"v": raw.payload.get("updated_at", "")}, cache_ttl=7 * 86400)
        raw.payload |= detail
        return raw

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        meta = {m["name"].lower(): m.get("value") for m in p.get("metadata") or [] if isinstance(m.get("value"), str)}
        employment = next((v for k, v in meta.items() if "employment" in k or "time type" in k), None)
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["title"],
            company=p.get("company_name") or self.company_name(p["_board"]), description_html=p.get("content"),
            location=(p.get("location") or {}).get("name"), employment=employment,
            category=", ".join(d["name"] for d in p.get("departments") or [])[:200] or None,
            posted_at=to_datetime(p.get("first_published")), expires_at=to_datetime(p.get("application_deadline")))

    async def check_open(self, external_id):
        board, _, job_id = external_id.partition(":")
        return await _open_unless_gone(self, f"{self.board_url(board)}/{job_id}")


@register
class Lever(CompanyBoards):
    info = SourceInfo(
        key="lever", name="Lever company boards", homepage="https://www.lever.co", kind="company_boards", min_interval=0.5,
        access_notes="Lever's public Postings API, which companies use to publish their own openings.")
    setting = "lever_boards"

    def board_url(self, board):
        return f"https://api.lever.co/v0/postings/{board}?mode=json"

    def listings(self, board, data):
        return [RawJob(f"{board}:{j['id']}", j["hostedUrl"], j | {"_board": board}, j["text"], self._location(j), j.get("workplaceType") == "remote" or None)
                for j in data]

    @staticmethod
    def _location(job: dict) -> str | None:
        c = job.get("categories") or {}
        text = "; ".join(c.get("allLocations") or [c.get("location") or ""])
        return f"{text}, India" if job.get("country") == "IN" and text and "india" not in text.lower() else text or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        c = p.get("categories") or {}
        sections = "".join(f"<h3>{s.get('text', '')}</h3><ul>{s.get('content', '')}</ul>" for s in p.get("lists") or [])
        salary = p.get("salaryRange") or {}
        mode = p.get("workplaceType")
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, apply_url=p.get("applyUrl"), title=p["text"],
            company=self.company_name(p["_board"]), description_html=(p.get("description") or "") + sections + (p.get("additional") or ""),
            location=self._location(p), mode=mode if mode in ("remote", "hybrid", "onsite") else None, employment=c.get("commitment"),
            category=" / ".join(v for v in (c.get("department"), c.get("team")) if v)[:200] or None,
            salary_min=salary.get("min"), salary_max=salary.get("max"), currency=salary.get("currency"), period=to_period(salary.get("interval")),
            posted_at=to_datetime(p.get("createdAt")))

    async def check_open(self, external_id):
        board, _, job_id = external_id.partition(":")
        return await _open_unless_gone(self, f"https://api.lever.co/v0/postings/{board}/{job_id}")


@register
class Ashby(CompanyBoards):
    info = SourceInfo(
        key="ashby", name="Ashby company boards", homepage="https://www.ashbyhq.com", kind="company_boards", min_interval=0.5,
        access_notes="Ashby's public Job Postings API, which companies use to publish their own openings.")
    setting = "ashby_boards"

    def board_url(self, board):
        return f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"

    def listings(self, board, data):
        return [RawJob(f"{board}:{j['id']}", j["jobUrl"], j | {"_board": board}, j["title"], self._location(j), j.get("isRemote") or None)
                for j in data.get("jobs", []) if j.get("isListed", True)]

    @staticmethod
    def _location(job: dict) -> str | None:
        country = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        names = [job.get("location"), *(s.get("location") for s in job.get("secondaryLocations") or []), country]
        return "; ".join(dict.fromkeys(n for n in names if n)) or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        parts = (p.get("compensation") or {}).get("summaryComponents") or []
        pay = next((c for c in parts if c.get("compensationType") == "Salary"), {})
        mode = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}.get((p.get("workplaceType") or "").lower())
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, apply_url=p.get("applyUrl"), title=p["title"],
            company=self.company_name(p["_board"]), description_html=p.get("descriptionHtml") or html_to_text(p.get("descriptionPlain")),
            location=self._location(p), mode=mode, remote=p.get("isRemote") or None,
            employment={"FullTime": "Full-time", "PartTime": "Part-time", "Intern": "Internship"}.get(p.get("employmentType"), p.get("employmentType")),
            salary_min=pay.get("minValue"), salary_max=pay.get("maxValue"), currency=pay.get("currencyCode"), period=to_period(pay.get("interval")),
            category=p.get("department"), posted_at=to_datetime(p.get("publishedAt")))


@register
class Rippling(CompanyBoards):
    info = SourceInfo(
        key="rippling", name="Rippling company boards", homepage="https://www.rippling.com", kind="company_boards", min_interval=0.4,
        access_notes="Rippling's public Job Board API, which companies use to publish their own openings.")
    setting = "rippling_boards"
    detail_concurrency = 4

    def board_url(self, board):
        return f"https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs"

    def listings(self, board, data):
        # A job with several locations is listed once for each of them.
        jobs: dict[str, dict] = {}
        for j in data:
            job = jobs.setdefault(j["uuid"], j | {"_board": board, "_places": []})
            if place := (j.get("workLocation") or {}).get("label"):
                job["_places"].append(place)
        return [RawJob(f"{board}:{key}", j["url"], j, j["name"], "; ".join(j["_places"]) or None) for key, j in jobs.items()]

    async def fetch_job_details(self, raw: RawJob) -> RawJob:
        board, _, job_id = raw.external_id.partition(":")
        raw.payload |= await self.get_json(f"{self.board_url(board)}/{job_id}", cache_ttl=86400)
        return raw

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        text = p.get("description") or {}
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, title=p["name"], company=p.get("companyName") or self.company_name(p["_board"]),
            description_html=(text.get("role") or "") + (text.get("company") or ""), location="; ".join(p.get("workLocations") or p["_places"]) or None,
            employment=(p.get("employmentType") or {}).get("id"), category=(p.get("department") or {}).get("name") or (p.get("department") or {}).get("label"),
            posted_at=to_datetime(p.get("createdOn")))

    async def check_open(self, external_id):
        board, _, job_id = external_id.partition(":")
        return await _open_unless_gone(self, f"{self.board_url(board)}/{job_id}")


@register
class Workable(CompanyBoards):
    info = SourceInfo(
        key="workable", name="Workable company boards", homepage="https://www.workable.com", kind="company_boards", min_interval=6, cache_ttl=6 * 3600,
        access_notes="Workable's public jobs widget, which companies use to publish their own openings. It allows few requests, so results are kept for 6 hours.")
    setting = "workable_boards"
    board_concurrency = 1

    def board_url(self, board):
        return f"https://apply.workable.com/api/v1/widget/accounts/{board}?details=true"

    def listings(self, board, data):
        name = data.get("name") or self.company_name(board)
        return [RawJob(f"{board}:{j['shortcode']}", j["url"], j | {"_company": name}, j["title"], self._location(j), j.get("telecommuting") or None)
                for j in data.get("jobs", [])]

    @staticmethod
    def _location(job: dict) -> str | None:
        return ", ".join(job[k] for k in ("city", "state", "country") if job.get(k)) or None

    def normalize_job(self, raw: RawJob):
        p = raw.payload
        return build_job(
            source_key=self.info.key, external_id=raw.external_id, url=raw.url, apply_url=p.get("application_url"), title=p["title"], company=p["_company"],
            description_html=p.get("description"), location=self._location(p), remote=p.get("telecommuting") or None, employment=p.get("employment_type"),
            category=p.get("department") or None, posted_at=to_datetime(p.get("published_on") or p.get("created_at")))
