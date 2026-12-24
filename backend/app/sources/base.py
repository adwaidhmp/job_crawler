"""Common interface for job sources.

To add a source, create a module in this package with a SourceAdapter subclass decorated with @register.
Nothing else in the application needs to change.
"""
import importlib
import pkgutil
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar

from app.core.config import Settings
from app.schemas.jobs_internal import NormalizedJob, RawJob, SearchQuery, SourceStatus
from app.services.crawling.fetcher import Fetcher
from app.utils import extract
from app.utils.taxonomy import parse_place, seniority_of
from app.utils.text import html_to_text, is_http_url


@dataclass(frozen=True)
class SourceInfo:
    key: str
    name: str
    homepage: str
    kind: str  # api | feed | company_boards | career_pages | search_api
    access_notes: str  # how access is permitted, and what the source asks for in return
    credentials: tuple[str, ...] = ()  # environment variables that must be set
    cache_ttl: int = 3600
    min_interval: float = 1.0


class SourceAdapter(ABC):
    info: ClassVar[SourceInfo]
    detail_concurrency: ClassVar[int] = 1  # parallel fetch_job_details calls; rate limits still apply

    def __init__(self, fetcher: Fetcher, settings: Settings) -> None:
        self.fetcher = fetcher
        self.settings = settings
        self.warnings: list[str] = []  # partial failures: the source worked, but not completely

    @abstractmethod
    def search_jobs(self, query: SearchQuery) -> AsyncIterator[RawJob]:
        """Yield listings as they are found. Filtering beyond what the source offers is done by the engine."""

    async def fetch_job_details(self, raw: RawJob) -> RawJob:
        """Complete a listing. Only sources whose search results are abbreviated need to override this."""
        return raw

    @abstractmethod
    def normalize_job(self, raw: RawJob) -> NormalizedJob | None:
        """Map the source's payload to the common shape, or None when essential facts are missing."""

    def get_source_status(self) -> SourceStatus:
        if self.info.key in self.settings.sources_disabled:
            return SourceStatus(False, "Disabled in configuration (SOURCES_DISABLED)")
        missing = [name for name in self.info.credentials if not getattr(self.settings, name.lower(), None)]
        if missing:
            return SourceStatus(False, f"Needs credentials: {', '.join(missing)}")
        return SourceStatus(True)

    async def check_open(self, external_id: str) -> bool | None:
        """Whether a known listing is still open. None when the source offers no way to ask."""
        return None

    async def get_json(self, url: str, **kwargs):
        kwargs.setdefault("cache_ttl", self.info.cache_ttl)
        kwargs.setdefault("min_interval", self.info.min_interval)
        return (await self.fetcher.get(url, **kwargs)).json()


_REGISTRY: dict[str, type[SourceAdapter]] = {}


def register(cls: type[SourceAdapter]) -> type[SourceAdapter]:
    if cls.info.key in _REGISTRY and _REGISTRY[cls.info.key] is not cls:
        raise ValueError(f"Duplicate source key {cls.info.key}")
    _REGISTRY[cls.info.key] = cls
    return cls


def all_sources() -> dict[str, type[SourceAdapter]]:
    import app.sources as package
    for module in pkgutil.iter_modules(package.__path__):
        importlib.import_module(f"{package.__name__}.{module.name}")
    return dict(sorted(_REGISTRY.items()))


# --- Shared normalisation ---------------------------------------------------------------------------
_PERIODS = {"yearly": "year", "annual": "year", "annually": "year", "year": "year", "1 year": "year", "per-year-salary": "year",
            "monthly": "month", "month": "month", "1 month": "month", "per-month-salary": "month", "weekly": "week", "week": "week",
            "fortnightly": "fortnight", "daily": "day", "day": "day", "hourly": "hour", "hour": "hour", "1 hour": "hour",
            "per-hour-wage": "hour"}


def to_period(value: str | None) -> str | None:
    return _PERIODS.get((value or "").strip().lower())


def to_datetime(value) -> datetime | None:
    """Parse ISO strings and Unix timestamps in seconds or milliseconds."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def to_amount(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def build_job(*, source_key: str, external_id, url: str, title: str | None, company: str | None, description_html: str | None = None,
              apply_url: str | None = None, location: str | None = None, remote: bool | None = None, mode: str | None = None,
              employment: str | None = None, tags: list[str] | None = None, salary_min=None, salary_max=None,
              currency: str | None = None, period: str | None = None, restrictions: list[str] | None = None,
              worldwide: bool | None = None, seniority: str | None = None, **extra) -> NormalizedJob | None:
    """Fill the common shape, reading experience, skills and similar facts from the description text."""
    title = " ".join(html_to_text(title).split())
    company = " ".join(html_to_text(company).split())
    if not title or not company or not is_http_url(url) or not external_id:
        return None
    description = html_to_text(description_html)
    place = parse_place(", ".join(restrictions) if restrictions else location)
    mode = mode or ("remote" if remote else None) or extract.work_mode(location, title)
    scope = None
    if mode == "remote":
        if place.countries and not place.worldwide:
            scope = "restricted"
        elif worldwide or place.worldwide:
            scope = "worldwide"
    low, high = extract.experience_range(description)
    skills = extract.split_skills(title, description, tags)
    minimum, maximum = to_amount(salary_min), to_amount(salary_max)
    has_salary = bool((minimum or maximum) and currency)
    for key in ("company_logo", "company_url"):
        if extra.get(key) and (not is_http_url(extra[key]) or len(extra[key]) > 1000):
            extra[key] = None
    return NormalizedJob(
        source_key=source_key, external_id=str(external_id), url=url, apply_url=apply_url if is_http_url(apply_url) else url,
        title=title[:300], company=company[:200], description=description, location=(location or None) and location[:500],
        countries=list(place.countries), remote_scope=scope, work_mode=mode,
        employment_type=extract.employment_type(employment) or ("internship" if seniority_of(title) == "intern" else None),
        seniority=seniority or seniority_of(title), experience_min=low, experience_max=high,
        education=extract.education_requirement(description),
        salary_min=minimum if has_salary else None, salary_max=maximum if has_salary else None,
        salary_currency=currency.upper()[:3] if has_salary else None, salary_period=(period or None) if has_salary else None,
        required_skills=skills.required, preferred_skills=skills.preferred, mentioned_skills=skills.mentioned, **extra,
    )
