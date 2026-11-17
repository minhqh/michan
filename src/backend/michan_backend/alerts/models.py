"""Persistent alert episodes and desired Gateway alarm state."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime
from michan_backend.dashboard.models import identifier_type


class Alert(Base):
    """Versioned active/resolved condition for one sensor,
    security source or Gateway."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('SECURITY','GATEWAY_OFFLINE','SENSOR_FAULT')",
            name="kind"
        ),
        CheckConstraint("status IN ('ACTIVE','RESOLVED')", name="status"),
        CheckConstraint(
            "version>=1 AND ((status='ACTIVE' AND resolved_at IS NULL) OR (status='RESOLVED' AND resolved_at IS NOT NULL))",
            name="lifecycle",
        ),
        Index(
            "uq_alerts_active_source",
            "kind",
            "source_id",
            unique=True,
            sqlite_where=text("status='ACTIVE'"),
            postgresql_where=text("status='ACTIVE'"),
        ),
    )

    alert_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    source_id: Mapped[str] = mapped_column(String(256))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    version: Mapped[int] = mapped_column(Integer)


class AlarmOutput(Base):
    """Desired security alarm and versioned delivery receipt,
    separate from hardware proof."""

    __tablename__ = "alarm_outputs"
    __table_args__ = (
        CheckConstraint("desired IN ('ACTIVE','INACTIVE')", name="desired"),
        CheckConstraint(
            "delivery_status IN ('PENDING','SIMULATED','UNSUPPORTED','UNKNOWN')",
            name="delivery_status",
        ),
        CheckConstraint(
            "version>=1 AND delivered_version>=0 AND delivered_version<=version",
            name="version",
        ),
    )

    gateway_id: Mapped[str] = mapped_column(identifier_type(64), primary_key=True)
    desired: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer)
    delivered_version: Mapped[int] = mapped_column(Integer)
    delivery_status: Mapped[str] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
