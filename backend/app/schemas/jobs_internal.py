"""Types passed between source adapters and the discovery engine."""
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


@dataclass(frozen=True)
class SearchQuery:
    role: str
    titles: tuple[str, ...]  # role plus related titles
    skills: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()  # parsed from locations; empty means anywhere
    work_modes: tuple[str, ...] = ()
    posted_within_days: int | None = None


@dataclass
class RawJob:
    """A listing as the source returned it. title/location let the engine skip irrelevant ones cheaply."""

    external_id: str
    url: str
    payload: dict
    title: str
    location: str | None = None
    remote: bool | None = None


class NormalizedJob(BaseModel):
    source_key: str
    external_id: str = Field(min_length=1, max_length=500)
    url: str = Field(max_length=2000)
    apply_url: str = Field(max_length=2000)
    title: str = Field(min_length=2, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    company_logo: str | None = Field(None, max_length=1000)
    company_url: str | None = Field(None, max_length=1000)
    description: str = ""
    location: str | None = Field(None, max_length=500)
    countries: list[str] = []
    remote_scope: str | None = None
    work_mode: str | None = None
    employment_type: str | None = None
    seniority: str | None = None
    experience_min: float | None = None
    experience_max: float | None = None
    education: str | None = None
    category: str | None = Field(None, max_length=200)
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    required_skills: list[str] = []
    preferred_skills: list[str] = []
    mentioned_skills: list[str] = []

    @field_validator("url", "apply_url")
    @classmethod
    def _http_only(cls, value: str) -> str:
        from app.utils.text import is_http_url
        if not is_http_url(value):
            raise ValueError("not an http(s) URL")
        return value


@dataclass
class SourceStatus:
    available: bool
    reason: str | None = None


@dataclass
class SourceProgress:
    scanned: int = 0
    warnings: list[str] = field(default_factory=list)
