from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps


class JobSource(Timestamps, Base):
    __tablename__ = "job_sources"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    homepage: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(30))
    access_notes: Mapped[str] = mapped_column(Text, default="")
    last_success_at: Mapped[datetime | None]
    last_failure_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(default=0)


class Job(Timestamps, Base):
    """One canonical vacancy. Unknown facts stay NULL; they are never guessed."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_company_title", "company_norm", "title_norm"),
        Index("ix_jobs_status_posted", "status", "posted_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    title_norm: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200))
    company_norm: Mapped[str] = mapped_column(String(200))
    company_logo: Mapped[str | None] = mapped_column(String(1000))
    company_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str | None] = mapped_column(String(500))
    countries: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    # worldwide | restricted | NULL (unknown, or not remote)
    remote_scope: Mapped[str | None] = mapped_column(String(20))
    work_mode: Mapped[str | None] = mapped_column(String(20))  # remote | hybrid | onsite
    employment_type: Mapped[str | None] = mapped_column(String(20))
    seniority: Mapped[str | None] = mapped_column(String(20))
    experience_min: Mapped[float | None]
    experience_max: Mapped[float | None]
    education: Mapped[str | None] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(200))
    salary_min: Mapped[float | None]
    salary_max: Mapped[float | None]
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(10))
    salary_usd_annual: Mapped[float | None] = mapped_column(index=True)  # approximate; sorting/filtering only
    apply_url: Mapped[str] = mapped_column(String(2000))
    posted_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | expired
    expired_reason: Mapped[str | None] = mapped_column(String(200))
    content_hash: Mapped[str] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())

    links: Mapped[list["JobSourceLink"]] = relationship(
        back_populates="job", passive_deletes=True, order_by="JobSourceLink.id")
    skills: Mapped[list["JobSkill"]] = relationship(back_populates="job", passive_deletes=True)


class JobSourceLink(Timestamps, Base):
    __tablename__ = "job_source_links"
    __table_args__ = (UniqueConstraint("source_key", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    source_key: Mapped[str] = mapped_column(ForeignKey("job_sources.key", ondelete="RESTRICT"))
    external_id: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(2000))
    apply_url: Mapped[str] = mapped_column(String(2000))
    url_norm: Mapped[str] = mapped_column(String(2000), index=True)
    raw_payload: Mapped[dict | None] = mapped_column(JSONB)  # purged after RAW_PAYLOAD_RETENTION_DAYS
    is_open: Mapped[bool] = mapped_column(default=True)
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_checked_at: Mapped[datetime | None]

    job: Mapped[Job] = relationship(back_populates="links")


class JobSkill(Base):
    __tablename__ = "job_skills"
    __table_args__ = (CheckConstraint("requirement IN ('required', 'preferred', 'mentioned')", name="requirement"),)

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    skill: Mapped[str] = mapped_column(String(60), primary_key=True, index=True)
    requirement: Mapped[str] = mapped_column(String(10))

    job: Mapped[Job] = relationship(back_populates="skills")


class JobMatchResult(Timestamps, Base):
    """Score for one job against one profile. The hashes make it a cache: unchanged pairs are not re-analysed."""

    __tablename__ = "job_match_results"
    __table_args__ = (
        UniqueConstraint("profile_id", "job_id"),
        Index("ix_matches_profile_score", "profile_id", "score"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_search_profiles.id", ondelete="CASCADE"))
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    score: Mapped[int]
    method: Mapped[str] = mapped_column(String(10))  # ai | rules
    model: Mapped[str | None] = mapped_column(String(80))
    breakdown: Mapped[list[dict]] = mapped_column(JSONB)
    matched_skills: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    missing_skills: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    explanation: Mapped[str] = mapped_column(Text)
    concerns: Mapped[list[str]] = mapped_column(JSONB, default=list)
    recommended_action: Mapped[str] = mapped_column(String(200))
