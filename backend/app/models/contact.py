from datetime import datetime

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps


class CompanyContacts(Timestamps, Base):
    """What a company publishes about how to reach it. One row per company, shared by all its jobs."""

    __tablename__ = "company_contacts"

    company_norm: Mapped[str] = mapped_column(String(200), primary_key=True)
    company: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20))  # searching | done | failed
    website: Mapped[str | None] = mapped_column(String(1000))
    website_guessed: Mapped[bool] = mapped_column(default=False)  # found from the company's name, not stated anywhere
    items: Mapped[list[dict]] = mapped_column(JSONB, default=list)  # kind, value, hr, page
    started_at: Mapped[datetime]
    checked_at: Mapped[datetime | None]
