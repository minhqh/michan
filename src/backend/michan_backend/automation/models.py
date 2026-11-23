"""Persistent suggestion lifecycle and telemetry rule watermarks."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime
from michan_backend.dashboard.models import identifier_type


class Suggestion(Base):
    """Deduplicated proposal with TTL, decision provenance and optional admitted command."""
    __tablename__ = "suggestions"
    __table_args__ = (
        UniqueConstraint("source", "trigger_key", "device_id", "intent"),
        CheckConstraint("source IN ('TEMP_RULE','RECOMMENDER')", name="source"),
        CheckConstraint(
            "status IN ('PENDING','CONFIRMED','DECLINED','EXPIRED','AUTO_DISPATCHED','SKIPPED')",
            name="status",
        ),
        CheckConstraint("expires_at>created_at AND version>=1", name="lifecycle"),
    )

    suggestion_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    trigger_key: Mapped[str] = mapped_column(String(256))
    device_id: Mapped[str] = mapped_column(
        identifier_type(),
        ForeignKey("dashboard_devices.device_id", ondelete="RESTRICT"),
    )
    intent: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer)
    decided_by: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cmd_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
        unique=True
    )
    reason: Mapped[str | None] = mapped_column(String(40))
    recommendation_payload: Mapped[str | None] = mapped_column(Text)
    action_results: Mapped[str | None] = mapped_column(Text)


class FlowWatermark(Base):
    """Latest sample time already considered by a sensor/quantity automation flow."""
    __tablename__ = "flow_watermarks"
    source_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    measured_at: Mapped[datetime] = mapped_column(UTCDateTime)
