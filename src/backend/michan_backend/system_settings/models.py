"""Singleton home settings and durable versioned Gateway synchronization metadata."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime


class SystemSettings(Base):
    """Singleton versioned home settings with actor and update metadata."""
    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint("settings_id = 1", name="singleton"),
        CheckConstraint("automation_mode IN ('Suggest', 'Auto')", name="valid_mode"),
        CheckConstraint("temperature_threshold_tenths BETWEEN 0 AND 500", name="temperature_range"),
        CheckConstraint("max_sensor_age_seconds BETWEEN 1 AND 3600", name="sensor_age_range"),
        CheckConstraint("suggestion_ttl_seconds BETWEEN 1 AND 3600", name="suggestion_ttl_range"),
        CheckConstraint("settings_version >= 1", name="positive_version"),
    )

    settings_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    automation_mode: Mapped[str] = mapped_column(String(8), nullable=False)
    temperature_threshold_tenths: Mapped[int] = mapped_column(Integer, nullable=False)
    away_mode: Mapped[bool] = mapped_column(
        Boolean(create_constraint=True, name="away_boolean"),
        nullable=False
    )
    confirm_override_enabled: Mapped[bool] = mapped_column(
        Boolean(create_constraint=True, name="confirm_boolean"),
        nullable=False
    )
    max_sensor_age_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    suggestion_ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    settings_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_by: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class GatewaySyncState(Base):
    """Persist the Gateway's desired settings version and most recent acknowledgement."""
    __tablename__ = "gateway_sync_state"
    __table_args__ = (
        CheckConstraint("settings_id = 1", name="singleton"),
        CheckConstraint("desired_gateway_version >= 1", name="positive_desired"),
        CheckConstraint(
            "acknowledged_gateway_version IS NULL OR "
            "(acknowledged_gateway_version >= 1 AND acknowledged_gateway_version <= desired_gateway_version)",
            name="ack_range",
        ),
        CheckConstraint(
            "(acknowledged_gateway_version IS NULL AND last_ack_at IS NULL) OR "
            "(acknowledged_gateway_version IS NOT NULL AND last_ack_at IS NOT NULL)",
            name="ack_pair",
        ),
    )

    settings_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("system_settings.settings_id", ondelete="RESTRICT"),
        primary_key=True,
        autoincrement=False
    )
    gateway_id: Mapped[str] = mapped_column(String(64), nullable=False)
    desired_gateway_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    acknowledged_gateway_version: Mapped[int | None] = mapped_column(BigInteger)
    last_ack_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
