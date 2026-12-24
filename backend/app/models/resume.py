from datetime import datetime

from sqlalchemy import ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Resume(Base):
    """The resume a user uploaded. Kept in the database, so backups and account deletion include it."""

    __tablename__ = "resumes"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    filename: Mapped[str] = mapped_column(String(160))
    size: Mapped[int]
    uploaded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # only read to download it
