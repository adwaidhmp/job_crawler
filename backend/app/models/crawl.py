from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps
from app.models.user import JobSearchProfile


class CrawlSession(Timestamps, Base):
    __tablename__ = "crawl_sessions"
    __table_args__ = (
        Index("ix_sessions_user_created", "user_id", "created_at"),
        Index("ix_sessions_status", "status", "heartbeat_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_search_profiles.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | scheduled | page
    # queued | crawling | matching | completed | partial | failed
    status: Mapped[str] = mapped_column(String(20), default="queued")
    criteria: Mapped[dict] = mapped_column(JSONB)  # snapshot of what was searched for
    listings_scanned: Mapped[int] = mapped_column(default=0)
    jobs_found: Mapped[int] = mapped_column(default=0)
    jobs_new: Mapped[int] = mapped_column(default=0)
    jobs_matched: Mapped[int] = mapped_column(default=0)
    jobs_ai_analyzed: Mapped[int] = mapped_column(default=0)
    ai_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|used|partial|unavailable|disabled
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    profile: Mapped[JobSearchProfile] = relationship()
    source_runs: Mapped[list["CrawlSourceRun"]] = relationship(
        back_populates="session", passive_deletes=True, order_by="CrawlSourceRun.source_key")


class CrawlSourceRun(Timestamps, Base):
    __tablename__ = "crawl_source_runs"
    __table_args__ = (UniqueConstraint("session_id", "source_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("crawl_sessions.id", ondelete="CASCADE"))
    source_key: Mapped[str] = mapped_column(ForeignKey("job_sources.key", ondelete="CASCADE"), index=True)
    # pending | running | succeeded | partial | failed | skipped
    status: Mapped[str] = mapped_column(String(20), default="pending")
    listings_scanned: Mapped[int] = mapped_column(default=0)
    jobs_kept: Mapped[int] = mapped_column(default=0)
    jobs_new: Mapped[int] = mapped_column(default=0)
    message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    session: Mapped[CrawlSession] = relationship(back_populates="source_runs")


class CrawlSessionJob(Base):
    __tablename__ = "crawl_session_jobs"

    session_id: Mapped[int] = mapped_column(ForeignKey("crawl_sessions.id", ondelete="CASCADE"), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True, index=True)
    is_new: Mapped[bool] = mapped_column(default=False)
