from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps

APPLICATION_STATUSES = ("interested", "saved", "applied", "interview", "rejected", "offer", "not_interested")


class User(Timestamps, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # stored lower-case
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True)
    notification_preferences: Mapped[dict] = mapped_column(JSONB, default=dict)


class UserProfile(Timestamps, Base):
    """What a user says about themselves. Created the first time they save it."""
    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    contact_email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(30))
    city: Mapped[str | None] = mapped_column(String(120))
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    github_url: Mapped[str | None] = mapped_column(String(300))
    portfolio_url: Mapped[str | None] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(120), default="")
    experience: Mapped[str | None] = mapped_column(String(10))
    skills: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    locations: Mapped[list[str]] = mapped_column(ARRAY(String(120)), default=list)
    work_modes: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list)
    employment_types: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list)


class JobSearchProfile(Timestamps, Base):
    __tablename__ = "job_search_profiles"
    __table_args__ = (Index("ix_profiles_user_saved", "user_id", "is_saved"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    # False for one-off searches, which are kept for their results but not listed as saved profiles.
    is_saved: Mapped[bool] = mapped_column(default=True)
    role: Mapped[str] = mapped_column(String(120))
    experience_min: Mapped[float]
    experience_max: Mapped[float | None]
    skills: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    locations: Mapped[list[str]] = mapped_column(ARRAY(String(120)), default=list)
    work_modes: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list)
    employment_types: Mapped[list[str]] = mapped_column(ARRAY(String(20)), default=list)
    expected_salary: Mapped[int | None]
    salary_currency: Mapped[str] = mapped_column(String(3), default="INR")
    posted_within_days: Mapped[int | None]
    industries: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    excluded_companies: Mapped[list[str]] = mapped_column(ARRAY(String(200)), default=list)
    criteria_hash: Mapped[str] = mapped_column(String(64), index=True)

    schedule: Mapped["ScheduledSearch | None"] = relationship(
        back_populates="profile", passive_deletes=True, uselist=False)


class ScheduledSearch(Timestamps, Base):
    __tablename__ = "scheduled_searches"
    __table_args__ = (
        CheckConstraint("interval_hours IN (6, 12, 24)", name="interval_allowed"),
        Index("ix_scheduled_due", "enabled", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("job_search_profiles.id", ondelete="CASCADE"), unique=True)
    interval_hours: Mapped[int]
    enabled: Mapped[bool] = mapped_column(default=True)
    next_run_at: Mapped[datetime]
    last_run_at: Mapped[datetime | None]

    profile: Mapped[JobSearchProfile] = relationship(back_populates="schedule")


class SavedJob(Base):
    __tablename__ = "saved_jobs"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class JobApplication(Timestamps, Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        CheckConstraint("status IN (%s)" % ", ".join(f"'{s}'" for s in APPLICATION_STATUSES), name="status_allowed"),  # noqa: UP031
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # RESTRICT: a job a user is tracking must never disappear underneath them.
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="interested")
    notes: Mapped[str] = mapped_column(Text, default="")
    applied_on: Mapped[date | None]
    interview_at: Mapped[datetime | None]

    job: Mapped["Job"] = relationship()  # noqa: F821


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        # One notification per user and subject, so the same vacancy is never announced twice.
        UniqueConstraint("user_id", "dedupe_key"),
        Index("ix_notifications_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("crawl_sessions.id", ondelete="SET NULL"))
    dedupe_key: Mapped[str] = mapped_column(String(120))
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
