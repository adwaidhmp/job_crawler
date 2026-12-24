"""Request and response bodies of the REST API."""
import re
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.schemas.search import EmploymentType, ExperienceLevel, Medium, SearchCriteria, Short, WorkMode
from app.services.crawling.safety import validate_url
from app.utils.taxonomy import canonical_skill

ApplicationStatus = Literal["interested", "saved", "applied", "interview", "rejected", "offer", "not_interested"]
SortKey = Literal["match", "newest", "experience", "salary", "company"]


class FromRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class LoginIn(BaseModel):
    # Accounts made with app.create_user may have a plain username instead of an email address.
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    notification_preferences: dict[str, bool]


class ResumeOut(FromRow):
    filename: str
    size: int
    uploaded_at: datetime


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class AccountProfile(BaseModel):
    """What the user tells about themselves: how to reach them, and the kind of job they want."""
    model_config = ConfigDict(from_attributes=True)
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    contact_email: EmailStr | None = None
    phone: str | None = None
    city: Medium | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    role: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    experience: ExperienceLevel | None = None
    skills: list[Short] = Field(default=[], max_length=40)
    locations: list[Medium] = Field(default=[], max_length=10)
    work_modes: list[WorkMode] = []
    employment_types: list[EmploymentType] = []

    @field_validator("contact_email", "phone", "city", "linkedin_url", "github_url", "portfolio_url", mode="before")
    @classmethod
    def _empty_is_none(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        if value and not (re.fullmatch(r"\+?[0-9 ().-]{6,29}", value) and sum(c.isdigit() for c in value) >= 6):
            raise ValueError("Enter a phone number, for example +91 98765 43210")
        return value

    @field_validator("linkedin_url", "github_url", "portfolio_url")
    @classmethod
    def _link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value if "://" in value else f"https://{value}"
        try:
            parts = urlsplit(value)
            ok = parts.scheme in ("http", "https") and "." in (parts.hostname or "") and not parts.username
        except ValueError:
            ok = False
        if not ok or len(value) > 300 or re.search(r"\s", value):
            raise ValueError("Enter a web address, for example https://github.com/yourname")
        return value

    @field_validator("role")
    @classmethod
    def _role(cls, value: str) -> str:
        if value and (len(value) < 2 or not any(ch.isalpha() for ch in value)):
            raise ValueError("Enter a job role, for example “Python Backend Developer”")
        return " ".join(value.split())

    @field_validator("skills")
    @classmethod
    def _skills(cls, value: list[str]) -> list[str]:
        return list({s.lower(): s for s in map(canonical_skill, value)}.values())

    @field_validator("locations", "work_modes", "employment_types")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list({v.lower(): v for v in value}.values())


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_match: bool | None = None
    high_match: bool | None = None
    saved_search: bool | None = None
    expiring: bool | None = None
    search_failed: bool | None = None


class ScheduleOut(FromRow):
    interval_hours: int
    enabled: bool
    next_run_at: datetime
    last_run_at: datetime | None


class ProfileIn(SearchCriteria):
    name: Medium


class ProfilePatch(BaseModel):
    """Only the fields that are sent change. The merged result is validated as a whole."""
    model_config = ConfigDict(extra="allow")
    name: Medium | None = None


class ProfileOut(BaseModel):
    id: int
    name: str
    criteria: SearchCriteria
    schedule: ScheduleOut | None
    last_search_id: int | None = None
    created_at: datetime
    updated_at: datetime


class SearchStartIn(BaseModel):
    """Either an existing profile, or criteria for a one-off search."""
    profile_id: int | None = None
    criteria: SearchCriteria | None = None

    @field_validator("criteria")
    @classmethod
    def _one_of(cls, value, info):
        if value is not None and info.data.get("profile_id") is not None:
            raise ValueError("Send profile_id or criteria, not both")
        return value


class PageCrawlIn(BaseModel):
    """A company's careers page. “https://” may be left out."""
    url: str = Field(min_length=4, max_length=2000)

    @field_validator("url")
    @classmethod
    def _web_address(cls, value: str) -> str:
        value = value.strip()
        value = value if "://" in value else f"https://{value}"
        if " " in value or "." not in (urlsplit(value).hostname or ""):
            raise ValueError("Enter the web address of a careers page, for example company.com/careers")
        return validate_url(value)


class SourceRunOut(BaseModel):
    source_key: str
    name: str
    status: str
    listings_scanned: int
    jobs_kept: int
    jobs_new: int
    message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class SearchOut(BaseModel):
    id: int
    profile_id: int
    profile_saved: bool
    trigger: str
    status: str
    criteria: dict
    listings_scanned: int
    jobs_found: int
    jobs_new: int
    jobs_relevant: int
    jobs_high_match: int
    jobs_ai_analyzed: int
    ai_status: str
    sources_succeeded: int
    sources_partial: int
    sources_failed: int
    sources_skipped: int
    sources: list[SourceRunOut]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ContactOut(BaseModel):
    kind: Literal["email", "phone"]
    value: str
    hr: bool = Field(description="Published for hiring, as opposed to a general address or number")
    page: str | None = Field(description="Where it is published; null when it is in the job posting itself")


class ContactsOut(BaseModel):
    """Published contact details of the company. Nothing is guessed except, sometimes, which website is the company's."""
    status: Literal["none", "searching", "done", "failed"] = "none"
    website: str | None = None
    website_guessed: bool = False
    checked_at: datetime | None = None
    items: list[ContactOut] = []


class SourceLinkOut(BaseModel):
    source_key: str
    source_name: str
    url: str
    apply_url: str
    is_open: bool
    last_seen_at: datetime


class MatchOut(BaseModel):
    profile_id: int
    score: int
    band: Literal["excellent", "strong", "potential", "low"]
    method: Literal["ai", "rules"]
    model: str | None
    breakdown: list[dict]
    matched_skills: list[str]
    missing_skills: list[str]
    explanation: str
    concerns: list[str]
    recommended_action: str
    updated_at: datetime


class JobOut(BaseModel):
    id: int
    title: str
    company: str
    company_logo: str | None
    location: str | None
    remote_scope: str | None
    work_mode: str | None
    employment_type: str | None
    seniority: str | None
    experience_min: float | None
    experience_max: float | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_period: str | None
    apply_url: str
    posted_at: datetime | None
    expires_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    status: str
    expired_reason: str | None
    sources: list[SourceLinkOut]
    match: MatchOut | None
    is_new: bool = False
    is_saved: bool = False
    application_status: str | None = None
    contacts: ContactsOut = ContactsOut()


class JobDetailOut(JobOut):
    description: str
    company_url: str | None
    category: str | None
    education: str | None
    required_skills: list[str]
    preferred_skills: list[str]
    mentioned_skills: list[str]


class Page[T](BaseModel):
    items: list[T]
    total: int
    next_cursor: str | None  # send it back as cursor to get the following items; None at the end


class JobPage(Page[JobOut]):
    companies: list[str] = []


class ApplicationIn(BaseModel):
    job_id: int
    status: ApplicationStatus = "interested"
    notes: str = Field("", max_length=10_000)
    applied_on: date | None = None
    interview_at: datetime | None = None


class ApplicationPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ApplicationStatus | None = None
    notes: str | None = Field(None, max_length=10_000)
    applied_on: date | None = None
    interview_at: datetime | None = None


class ApplicationOut(BaseModel):
    id: int
    status: ApplicationStatus
    notes: str
    applied_on: date | None
    interview_at: datetime | None
    created_at: datetime
    updated_at: datetime
    job: JobOut


class MonitoringIn(BaseModel):
    profile_id: int
    interval_hours: Literal[6, 12, 24]


class MonitoringPatch(BaseModel):
    interval_hours: Literal[6, 12, 24] | None = None
    enabled: bool | None = None


class NotificationOut(FromRow):
    id: int
    type: str
    title: str
    body: str
    job_id: int | None
    session_id: int | None
    read_at: datetime | None
    created_at: datetime


class NotificationPage(Page[NotificationOut]):
    unread: int


class SourceOut(BaseModel):
    key: str
    name: str
    homepage: str
    kind: str
    access_notes: str
    available: bool
    reason: str | None
    credentials: list[str]
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_error: str | None
    consecutive_failures: int


class ConnectionOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    last_used_at: datetime


class ConnectorOut(BaseModel):
    url: str | None  # None while PUBLIC_URL is not set
    connections: list[ConnectionOut]


class SkillOut(BaseModel):
    name: str
    aliases: list[str]


class SkillGroupOut(BaseModel):
    name: str
    skills: list[SkillOut]
