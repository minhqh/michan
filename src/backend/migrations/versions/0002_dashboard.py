"""Create the dashboard catalog, telemetry history and observation tables."""
import sqlalchemy as sa
from alembic import context, op

revision = "0002_dashboard"
down_revision = "0001_identity_settings"
branch_labels = None
depends_on = None


def identifier_type(size: int = 128) -> sa.String:
    """Use revision-local identifier collation without importing evolving application models."""
    return sa.String(size, collation="BINARY").with_variant(
        sa.String(size, collation="C"), "postgresql"
    )


def upgrade() -> None:
    """Create the immutable catalog, telemetry and observation storage."""
    op.create_table(
        "dashboard_catalog",
        sa.Column("catalog_key", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("provisioned_at", sa.DateTime()),
        sa.Column("catalog_id", sa.String(36)),
        sa.Column("canonical_manifest", sa.Text()),
        sa.Column("fingerprint", sa.String(64)),
        sa.Column("cursor_key", sa.LargeBinary(32)),
        sa.Column("manifest_version", sa.Integer()),
        sa.CheckConstraint("catalog_key = 1", name=op.f("ck_dashboard_catalog_singleton")),
        sa.CheckConstraint(
            "(provisioned_at IS NULL AND catalog_id IS NULL AND canonical_manifest IS NULL AND fingerprint IS NULL AND cursor_key IS NULL AND manifest_version IS NULL) OR (provisioned_at IS NOT NULL AND catalog_id IS NOT NULL AND canonical_manifest IS NOT NULL AND fingerprint IS NOT NULL AND cursor_key IS NOT NULL AND manifest_version IS NOT NULL AND manifest_version = 1)",
            name=op.f("ck_dashboard_catalog_metadata_complete"),
        ),
    )
    op.create_table(
        "dashboard_gateways",
        sa.Column("gateway_id", identifier_type(64), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column(
            "catalog_key",
            sa.Integer(),
            sa.ForeignKey("dashboard_catalog.catalog_key", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.UniqueConstraint("catalog_key", name="uq_dashboard_gateways_catalog_key"),
    )
    op.create_table(
        "dashboard_devices",
        sa.Column("device_id", identifier_type(), primary_key=True),
        sa.Column(
            "gateway_id",
            identifier_type(64),
            sa.ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("type", sa.String(8), nullable=False),
        sa.UniqueConstraint(
            "gateway_id", "device_id",
            name="uq_dashboard_devices_gateway_id"
        ),
        sa.CheckConstraint(
            "type IN ('FAN','SERVO','LED')",
            name=op.f("ck_dashboard_devices_type")
        ),
    )
    op.create_table(
        "dashboard_sensors",
        sa.Column("sensor_id", identifier_type(), primary_key=True),
        sa.Column(
            "gateway_id",
            identifier_type(64),
            sa.ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("type", sa.String(8), nullable=False),
        sa.UniqueConstraint(
            "gateway_id", "sensor_id",
            name="uq_dashboard_sensors_gateway_id"
        ),
        sa.CheckConstraint(
            "type IN ('DHT11','LDR','REED')",
            name=op.f("ck_dashboard_sensors_type")
        ),
    )
    op.create_table(
        "dashboard_quantity_definitions",
        sa.Column(
            "sensor_id",
            identifier_type(),
            sa.ForeignKey("dashboard_sensors.sensor_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("quantity", sa.String(16), primary_key=True),
        sa.Column("unit", sa.String(8), nullable=False),
        sa.Column("numeric_kind", sa.String(8), nullable=False),
        sa.Column("min_value_text", sa.Text(), nullable=False),
        sa.Column("max_value_text", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "quantity IN ('temperature','humidity','light','door_open')",
            name=op.f("ck_dashboard_quantity_definitions_quantity")
        ),
        sa.CheckConstraint("numeric_kind IN ('number','integer')",
                           name=op.f("ck_dashboard_quantity_definitions_numeric_kind")),
    )
    op.create_table(
        "sensor_events",
        sa.Column("gateway_id", identifier_type(64), primary_key=True),
        sa.Column("event_id", identifier_type(), primary_key=True),
        sa.Column("sensor_id", identifier_type(), nullable=False),
        sa.Column("measured_at", sa.DateTime(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column(
            "is_replay",
            sa.Boolean(create_constraint=True, name="is_replay"),
            nullable=False
        ),
        sa.Column("ingest_revision", sa.BigInteger(), nullable=False),
        sa.Column("comparison_version", sa.Integer(), nullable=False),
        sa.Column("canonical_content", sa.Text(), nullable=False),
        sa.Column("quality_summary", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(
            ["gateway_id", "sensor_id"],
            ["dashboard_sensors.gateway_id", "dashboard_sensors.sensor_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("ingest_revision", name="uq_sensor_events_ingest_revision"),
        sa.CheckConstraint("ingest_revision > 0", name=op.f("ck_sensor_events_revision")),
        sa.CheckConstraint(
            "comparison_version = 1",
            name=op.f("ck_sensor_events_comparison_version")
        ),
        sa.CheckConstraint(
            "quality_summary IN ('VALID','PARTIAL','ALL_INVALID')",
            name=op.f("ck_sensor_events_quality_summary")
        ),
    )
    op.create_table(
        "sensor_event_quantities",
        sa.Column("gateway_id", identifier_type(64), primary_key=True),
        sa.Column("event_id", identifier_type(), primary_key=True),
        sa.Column("quantity", sa.String(16), primary_key=True),
        sa.Column("value_text", sa.Text()),
        sa.Column("quality", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(64)),
        sa.ForeignKeyConstraint(
            ["gateway_id", "event_id"],
            ["sensor_events.gateway_id", "sensor_events.event_id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(quality = 'VALID' AND value_text IS NOT NULL AND reason IS NULL) OR (quality IN ('MISSING','INVALID') AND value_text IS NULL AND reason IS NOT NULL)",
            name=op.f("ck_sensor_event_quantities_quality_value"),
        ),
    )
    op.create_table(
        "sensor_quantity_current",
        sa.Column("sensor_id", identifier_type(), primary_key=True),
        sa.Column("quantity", sa.String(16), primary_key=True),
        sa.Column("current_gateway_id", identifier_type(64)),
        sa.Column("current_event_id", identifier_type()),
        sa.Column("error_gateway_id", identifier_type(64)),
        sa.Column("error_event_id", identifier_type()),
        sa.ForeignKeyConstraint(
            ["sensor_id", "quantity"],
            [
                "dashboard_quantity_definitions.sensor_id",
                "dashboard_quantity_definitions.quantity",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["current_gateway_id", "current_event_id", "quantity"],
            [
                "sensor_event_quantities.gateway_id",
                "sensor_event_quantities.event_id",
                "sensor_event_quantities.quantity",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["error_gateway_id", "error_event_id", "quantity"],
            [
                "sensor_event_quantities.gateway_id",
                "sensor_event_quantities.event_id",
                "sensor_event_quantities.quantity",
            ],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(current_gateway_id IS NULL AND current_event_id IS NULL) OR (current_gateway_id IS NOT NULL AND current_event_id IS NOT NULL)",
            name=op.f("ck_sensor_quantity_current_current_pair"),
        ),
        sa.CheckConstraint(
            "(error_gateway_id IS NULL AND error_event_id IS NULL) OR (error_gateway_id IS NOT NULL AND error_event_id IS NOT NULL)",
            name=op.f("ck_sensor_quantity_current_error_pair"),
        ),
    )
    op.create_table(
        "telemetry_diagnostics",
        sa.Column("attempt_id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("gateway_id", identifier_type(64)),
        sa.Column("event_id", identifier_type()),
        sa.Column("sensor_id", identifier_type()),
        sa.Column("issues_json", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('QUALITY_ERROR','EVENT_ID_CONFLICT','INVALID_ENVELOPE','UNKNOWN_ID','RELATION_MISMATCH','INVALID_TIMESTAMP')",
            name=op.f("ck_telemetry_diagnostics_kind"),
        ),
    )
    op.create_table(
        "device_confirmed_observations",
        sa.Column(
            "device_id",
            identifier_type(),
            sa.ForeignKey("dashboard_devices.device_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("state", sa.String(8), nullable=False),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("last_command_id", identifier_type()),
        sa.Column("manual_override_until", sa.DateTime()),
        sa.Column("source_revision", sa.BigInteger(), nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=False),
        sa.CheckConstraint(
            "source_revision >= 0",
            name=op.f("ck_device_confirmed_observations_revision")
        ),
        sa.CheckConstraint(
            "state IN ('ON','OFF','OPEN','CLOSED')",
            name=op.f("ck_device_confirmed_observations_state")
        ),
        sa.CheckConstraint(
            "source_kind IN ('DRAFT_MOCK','FUTURE_VERIFIED')",
            name=op.f("ck_device_confirmed_observations_source_kind")
        ),
    )
    op.create_table(
        "gateway_last_seen",
        sa.Column(
            "gateway_id",
            identifier_type(64),
            sa.ForeignKey("dashboard_gateways.gateway_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_sensor_events_history",
        "sensor_events",
        ["measured_at", "gateway_id", "event_id"]
    )
    op.create_index(
        "ix_sensor_events_sensor_history",
        "sensor_events",
        ["sensor_id", "measured_at", "gateway_id", "event_id"]
    )
    op.create_index(
        "ix_sensor_events_gateway_history",
        "sensor_events",
        ["gateway_id", "measured_at", "event_id"]
    )
    op.create_index(
        "ix_telemetry_diagnostics_event",
        "telemetry_diagnostics",
        ["gateway_id", "event_id", "received_at"]
    )
    op.execute(sa.text("INSERT INTO dashboard_catalog (catalog_key) VALUES (1)"))


def downgrade() -> None:
    """Remove this revision only when the explicit disposable-test-database guard allows it."""
    if not context.config.attributes.get("disposable_test_database"):
        raise RuntimeError("Downgrade is restricted to disposable test databases")
    op.drop_index("ix_telemetry_diagnostics_event", table_name="telemetry_diagnostics")
    op.drop_index("ix_sensor_events_gateway_history", table_name="sensor_events")
    op.drop_index("ix_sensor_events_sensor_history", table_name="sensor_events")
    op.drop_index("ix_sensor_events_history", table_name="sensor_events")
    op.drop_table("gateway_last_seen")
    op.drop_table("device_confirmed_observations")
    op.drop_table("telemetry_diagnostics")
    op.drop_table("sensor_quantity_current")
    op.drop_table("sensor_event_quantities")
    op.drop_table("sensor_events")
    op.drop_table("dashboard_quantity_definitions")
    op.drop_table("dashboard_sensors")
    op.drop_table("dashboard_devices")
    op.drop_table("dashboard_gateways")
    op.drop_table("dashboard_catalog")
