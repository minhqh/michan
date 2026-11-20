"""Durable voice-request idempotency and crash-recovery ledger."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime


class VoiceRequest(Base):
    """Per-user request ledger preserving recognition ownership and terminal results."""
    __tablename__ = "voice_requests"
    __table_args__ = (
        CheckConstraint("state IN ('PROCESSING','COMPLETE')", name="state"),
        CheckConstraint("length(text) BETWEEN 1 AND 4096", name="text_length"),
    )

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        primary_key=True
    )
    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))
    process_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cmd_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT")
    )
    status_code: Mapped[int | None] = mapped_column(Integer)
    response: Mapped[str | None] = mapped_column(Text)
