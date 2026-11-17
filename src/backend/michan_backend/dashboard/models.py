"""Declarative dashboard schema shared with the existing backend metadata."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime


def identifier_type(size: int = 128) -> String:
    """Use a portable identifier column type with deterministic database comparison."""
    return String(size, collation="BINARY").with_variant(
        String(size, collation="C"),
        "postgresql"
    )


class DashboardCatalog(Base):
    """Immutable provisioned manifest, fingerprint and persisted history signing key."""
    __tablename__ = "dashboard_catalog"
    __table_args__ = (
        CheckConstraint("catalog_key = 1", name="singleton"),
        CheckConstraint(
            "(provisioned_at IS NULL AND catalog_id IS NULL AND canonical_manifest IS NULL AND fingerprint IS NULL AND cursor_key IS NULL AND manifest_version IS NULL) OR (provisioned_at IS NOT NULL AND catalog_id IS NOT NULL AND canonical_manifest IS NOT NULL AND fingerprint IS NOT NULL AND cursor_key IS NOT NULL AND manifest_version IS NOT NULL AND manifest_version = 1)",
            name="metadata_complete",
        ),
    )

    catalog_key: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
        nullable=False
    )
    provisioned_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    catalog_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    canonical_manifest: Mapped[str | None] = mapped_column(Text, nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cursor_key: Mapped[bytes | None] = mapped_column(LargeBinary(32), nullable=True)
    manifest_version: Mapped[int | None] = mapped_column(Integer, nullable=True)


class DashboardGateway(Base):
    """The provisioned home's Gateway identity and display name."""
    __tablename__ = "dashboard_gateways"
    __table_args__ = (UniqueConstraint("catalog_key"),)

    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        primary_key=True,
        nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    catalog_key: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("dashboard_catalog.catalog_key", ondelete="RESTRICT"),
        nullable=False,
    )


class DashboardDevice(Base):
    """Provisioned actuator identity, Gateway ownership and supported device kind."""
    __tablename__ = "dashboard_devices"
    __table_args__ = (
        UniqueConstraint("gateway_id", "device_id"),
        CheckConstraint("type IN ('FAN','SERVO','LED')", name="type"),
    )

    device_id: Mapped[str] = mapped_column(
        identifier_type(),
        primary_key=True,
        nullable=False
    )
    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(8), nullable=False)


class DashboardSensor(Base):
    """Provisioned sensor identity and measurement-producing hardware kind."""
    __tablename__ = "dashboard_sensors"
    __table_args__ = (
        UniqueConstraint("gateway_id", "sensor_id"),
        CheckConstraint("type IN ('DHT11','LDR','REED')", name="type"),
    )

    sensor_id: Mapped[str] = mapped_column(
        identifier_type(),
        primary_key=True,
        nullable=False
    )
    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(8), nullable=False)


class QuantityDefinition(Base):
    """Configured unit, numeric kind and admissible range for one sensor quantity."""
    __tablename__ = "dashboard_quantity_definitions"
    __table_args__ = (
        CheckConstraint(
            "quantity IN ('temperature','humidity','light','door_open')",
            name="quantity",
        ),
        CheckConstraint("numeric_kind IN ('number','integer')", name="numeric_kind"),
    )

    sensor_id: Mapped[str] = mapped_column(
        identifier_type(),
        ForeignKey("dashboard_sensors.sensor_id", ondelete="RESTRICT"),
        primary_key=True,
        nullable=False,
    )
    quantity: Mapped[str] = mapped_column(String(16), primary_key=True, nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    numeric_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    min_value_text: Mapped[str] = mapped_column(Text, nullable=False)
    max_value_text: Mapped[str] = mapped_column(Text, nullable=False)


class SensorEvent(Base):
    """Permanent deduplicated telemetry identity with exact canonical comparison content."""
    __tablename__ = "sensor_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["gateway_id", "sensor_id"],
            ["dashboard_sensors.gateway_id", "dashboard_sensors.sensor_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("ingest_revision"),
        CheckConstraint("ingest_revision > 0", name="revision"),
        CheckConstraint("comparison_version = 1", name="comparison_version"),
        CheckConstraint(
            "quality_summary IN ('VALID','PARTIAL','ALL_INVALID')",
            name="quality_summary",
        ),
    )

    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        primary_key=True,
        nullable=False
    )
    event_id: Mapped[str] = mapped_column(
        identifier_type(),
        primary_key=True,
        nullable=False
    )
    sensor_id: Mapped[str] = mapped_column(identifier_type(), nullable=False)
    measured_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    is_replay: Mapped[bool] = mapped_column(
        Boolean(create_constraint=True, name="is_replay"),
        nullable=False
    )
    ingest_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    comparison_version: Mapped[int] = mapped_column(Integer, nullable=False)
    canonical_content: Mapped[str] = mapped_column(Text, nullable=False)
    quality_summary: Mapped[str] = mapped_column(String(16), nullable=False)


class SensorEventQuantity(Base):
    """One event's exact numeric text or classified measurement-quality failure."""
    __tablename__ = "sensor_event_quantities"
    __table_args__ = (
        ForeignKeyConstraint(
            ["gateway_id", "event_id"],
            ["sensor_events.gateway_id", "sensor_events.event_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(quality = 'VALID' AND value_text IS NOT NULL AND reason IS NULL) OR (quality IN ('MISSING','INVALID') AND value_text IS NULL AND reason IS NOT NULL)",
            name="quality_value",
        ),
    )

    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        primary_key=True,
        nullable=False
    )
    event_id: Mapped[str] = mapped_column(
        identifier_type(),
        primary_key=True,
        nullable=False
    )
    quantity: Mapped[str] = mapped_column(String(16), primary_key=True, nullable=False)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SensorQuantityCurrent(Base):
    """Independent pointers to the latest valid and error samples for a quantity."""
    __tablename__ = "sensor_quantity_current"
    __table_args__ = (
        ForeignKeyConstraint(
            ["sensor_id", "quantity"],
            [
                "dashboard_quantity_definitions.sensor_id",
                "dashboard_quantity_definitions.quantity",
            ],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["current_gateway_id", "current_event_id", "quantity"],
            [
                "sensor_event_quantities.gateway_id",
                "sensor_event_quantities.event_id",
                "sensor_event_quantities.quantity",
            ],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["error_gateway_id", "error_event_id", "quantity"],
            [
                "sensor_event_quantities.gateway_id",
                "sensor_event_quantities.event_id",
                "sensor_event_quantities.quantity",
            ],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(current_gateway_id IS NULL AND current_event_id IS NULL) OR (current_gateway_id IS NOT NULL AND current_event_id IS NOT NULL)",
            name="current_pair",
        ),
        CheckConstraint(
            "(error_gateway_id IS NULL AND error_event_id IS NULL) OR (error_gateway_id IS NOT NULL AND error_event_id IS NOT NULL)",
            name="error_pair",
        ),
    )

    sensor_id: Mapped[str] = mapped_column(
        identifier_type(),
        primary_key=True,
        nullable=False
    )
    quantity: Mapped[str] = mapped_column(String(16), primary_key=True, nullable=False)
    current_gateway_id: Mapped[str | None] = mapped_column(
        identifier_type(64),
        nullable=True
    )
    current_event_id: Mapped[str | None] = mapped_column(
        identifier_type(),
        nullable=True
    )
    error_gateway_id: Mapped[str | None] = mapped_column(
        identifier_type(64),
        nullable=True
    )
    error_event_id: Mapped[str | None] = mapped_column(identifier_type(), nullable=True)


class TelemetryDiagnostic(Base):
    """Safe ingestion rejection/conflict evidence without unvalidated raw payloads."""
    __tablename__ = "telemetry_diagnostics"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('QUALITY_ERROR','EVENT_ID_CONFLICT','INVALID_ENVELOPE','UNKNOWN_ID','RELATION_MISMATCH','INVALID_TIMESTAMP')",
            name="kind",
        ),
    )

    attempt_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    gateway_id: Mapped[str | None] = mapped_column(identifier_type(64), nullable=True)
    event_id: Mapped[str | None] = mapped_column(identifier_type(), nullable=True)
    sensor_id: Mapped[str | None] = mapped_column(identifier_type(), nullable=True)
    issues_json: Mapped[str] = mapped_column(Text, nullable=False)


class DeviceConfirmedObservation(Base):
    """Ordered confirmed device state, separate from desired or merely sent commands."""
    __tablename__ = "device_confirmed_observations"
    __table_args__ = (
        CheckConstraint("source_revision >= 0", name="revision"),
        CheckConstraint("state IN ('ON','OFF','OPEN','CLOSED')", name="state"),
        CheckConstraint(
            "source_kind IN ('DRAFT_MOCK','FUTURE_VERIFIED','COMMAND_ACK')",
            name="source_kind"
        ),
        CheckConstraint(
            "observed_time_source IN ('SOURCE_APPLIED','BACKEND_RECEIVED','LEGACY')",
            name="observed_time_source"
        ),
    )

    device_id: Mapped[str] = mapped_column(
        identifier_type(),
        ForeignKey("dashboard_devices.device_id", ondelete="RESTRICT"),
        primary_key=True,
        nullable=False,
    )
    state: Mapped[str] = mapped_column(String(8), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_command_id: Mapped[str | None] = mapped_column(
        identifier_type(),
        nullable=True
    )
    manual_override_until: Mapped[datetime | None] = mapped_column(
        UTCDateTime,
        nullable=True
    )
    source_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    observed_time_source: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default='LEGACY'
    )


class GatewayLastSeen(Base):
    """Persistent high-water timestamp of trusted Gateway connection observations."""
    __tablename__ = "gateway_last_seen"
    gateway_id: Mapped[str] = mapped_column(
        identifier_type(64),
        ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
        primary_key=True,
        nullable=False,
    )
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


Index(
    "ix_sensor_events_history",
    SensorEvent.__table__.c.measured_at,
    SensorEvent.__table__.c.gateway_id,
    SensorEvent.__table__.c.event_id,
)

Index(
    "ix_sensor_events_sensor_history",
    SensorEvent.__table__.c.sensor_id,
    SensorEvent.__table__.c.measured_at,
    SensorEvent.__table__.c.gateway_id,
    SensorEvent.__table__.c.event_id,
)

Index(
    "ix_sensor_events_gateway_history",
    SensorEvent.__table__.c.gateway_id,
    SensorEvent.__table__.c.measured_at,
    SensorEvent.__table__.c.event_id,
)

Index(
    "ix_telemetry_diagnostics_event",
    TelemetryDiagnostic.__table__.c.gateway_id,
    TelemetryDiagnostic.__table__.c.event_id,
    TelemetryDiagnostic.__table__.c.received_at,
)

DASHBOARD_MODELS = (
    DashboardCatalog,
    DashboardGateway,
    DashboardDevice,
    DashboardSensor,
    QuantityDefinition,
    SensorEvent,
    SensorEventQuantity,
    SensorQuantityCurrent,
    TelemetryDiagnostic,
    DeviceConfirmedObservation,
    GatewayLastSeen,
)
TABLES = tuple(model.__table__ for model in DASHBOARD_MODELS)

# Same metadata, separate domain ownership. Do not add command tables to the
# dashboard catalog's empty-data or telemetry validation inventory.
from michan_backend.commands import models as command_models  # noqa: F401
