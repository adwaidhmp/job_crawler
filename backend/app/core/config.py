"""Application settings. Everything configurable comes from the environment / .env."""
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core import company_boards

INSECURE_DEFAULT_SECRET = "dev-only-insecure-secret-change-me-please"

Csv = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False
    cors_origins: Csv = ["http://localhost:5173"]

    database_url: str = "postgresql+psycopg://jobhunter:jobhunter@localhost:5432/jobhunter"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: SecretStr = SecretStr(INSECURE_DEFAULT_SECRET)
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    allow_registration: bool = True
    # Number of reverse proxies in front of the API whose X-Forwarded-For entry can be trusted.
    trusted_proxy_count: int = Field(0, ge=0, le=5)
    # The address that Claude reaches this server at. Setting it turns on the MCP connector.
    public_url: str | None = None
    # Hosts that connected apps may send users back to. Apps on the user's own computer are always allowed.
    oauth_redirect_hosts: Csv = ["claude.ai", "claude.com"]

    rate_limit_auth_per_minute: int = 10
    rate_limit_search_per_hour: int = 20
    rate_limit_api_per_minute: int = 300

    # --- AI ---
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_model: str = "gpt-5.4-mini"
    ai_enabled: bool = True
    ai_max_jobs_per_search: int = Field(40, ge=0, le=500)
    ai_batch_size: int = Field(5, ge=1, le=20)
    ai_concurrency: int = Field(3, ge=1, le=20)
    ai_min_rule_score: int = Field(45, ge=0, le=100)
    ai_timeout_seconds: float = 60
    ai_description_chars: int = 5000

    # --- Matching weights (normalised, so they need not add up to 100) ---
    weight_skills: float = Field(35, ge=0)
    weight_experience: float = Field(25, ge=0)
    weight_role: float = Field(20, ge=0)
    weight_location: float = Field(10, ge=0)
    weight_employment: float = Field(5, ge=0)
    weight_other: float = Field(5, ge=0)
    high_match_threshold: int = 75
    relevant_match_threshold: int = 60

    # --- Crawling ---
    crawler_user_agent: str = "JobHunterAI/1.0 (self-hosted job search)"
    crawl_concurrency: int = Field(6, ge=1, le=50)
    crawl_request_timeout: float = 25
    crawl_source_timeout: float = 300
    crawl_session_timeout: int = 900
    crawl_max_retries: int = Field(3, ge=0, le=8)
    crawl_max_response_mb: int = 30
    crawl_max_pages: int = Field(5, ge=1, le=50)
    crawl_max_jobs_per_source: int = Field(1000, ge=1)
    raw_payload_retention_days: int = 14
    unseen_job_expiry_days: int = 45

    # --- HR contacts: how many companies are looked up after a search (0: only when asked for a job) ---
    contact_companies_per_search: int = Field(30, ge=0, le=200)

    # --- Sources ---
    sources_disabled: Csv = []
    greenhouse_boards: Csv = Field(default=company_boards.GREENHOUSE, validate_default=True)
    lever_boards: Csv = Field(default=company_boards.LEVER, validate_default=True)
    ashby_boards: Csv = Field(default=company_boards.ASHBY, validate_default=True)
    rippling_boards: Csv = Field(default=company_boards.RIPPLING, validate_default=True)
    workable_boards: Csv = Field(default=company_boards.WORKABLE, validate_default=True)
    career_page_urls: Csv = []
    career_page_render_js: bool = False
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_country: str = "in"
    jooble_api_key: SecretStr | None = None
    brave_search_api_key: SecretStr | None = None

    @field_validator(
        "cors_origins", "oauth_redirect_hosts", "sources_disabled", "greenhouse_boards", "lever_boards",
        "ashby_boards", "rippling_boards", "workable_boards", "career_page_urls", mode="before",
    )
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator(
        "public_url", "openai_api_key", "openai_base_url", "adzuna_app_id", "adzuna_app_key",
        "jooble_api_key", "brave_search_api_key", mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("public_url")
    @classmethod
    def _origin_only(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value.strip().rstrip("/"))
        local = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")
        if not parts.hostname or not (parts.scheme == "https" or local) or parts.path or parts.query or parts.fragment or parts.username:
            raise ValueError("PUBLIC_URL must look like https://jobs.example.com, without a path")
        return f"{parts.scheme}://{parts.netloc.lower()}"

    @model_validator(mode="after")
    def _check(self):
        if self.environment == "production":
            secret = self.jwt_secret.get_secret_value()
            if secret == INSECURE_DEFAULT_SECRET or len(secret) < 32:
                raise ValueError("JWT_SECRET must be set to a random value of 32+ characters in production")
        if self.total_weight <= 0:
            raise ValueError("At least one matching weight must be greater than zero")
        return self

    @property
    def total_weight(self) -> float:
        return sum(self.weights.values())

    @property
    def weights(self) -> dict[str, float]:
        return {
            "skills": self.weight_skills, "experience": self.weight_experience,
            "role": self.weight_role, "location": self.weight_location,
            "employment": self.weight_employment, "other": self.weight_other,
        }

    @property
    def ai_configured(self) -> bool:
        return self.ai_enabled and self.openai_api_key is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()
