"""Durable voice, suggestions and alerts; preserve manual command invariants.

This revision is self-contained. It never imports current application models.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "0004_core_flows"
down_revision = "0003_device_control"
branch_labels = depends_on = None

OLD_ACCEPT = "(accepted_at IS NULL AND device_sequence IS NULL AND override_at_accept IS NULL AND dispatch_deadline_at IS NULL) OR (accepted_at IS NOT NULL AND device_sequence IS NOT NULL AND override_at_accept IS NOT NULL AND dispatch_deadline_at IS NOT NULL)"
NEW_ACCEPT = "(accepted_at IS NULL AND device_sequence IS NULL AND override_at_accept IS NULL AND dispatch_deadline_at IS NULL) OR (accepted_at IS NOT NULL AND device_sequence IS NOT NULL AND dispatch_deadline_at IS NOT NULL AND (command_source NOT IN ('UI_BUTTON','VOICE','HW_BUTTON') OR override_at_accept IS NOT NULL))"
OLD_OVERRIDE = "override_at_accept IS NULL OR override_at_accept>=accepted_at"
NEW_OVERRIDE = "command_source NOT IN ('UI_BUTTON','VOICE','HW_BUTTON') OR override_at_accept IS NULL OR override_at_accept>=accepted_at"


def command_checks(accept: str, override: str) -> None:
    """Replace command invariants while validating SQLite foreign keys across table rebuilds."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        was_deferred = connection.exec_driver_sql(
            "PRAGMA defer_foreign_keys"
        ).scalar_one()
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")

    with op.batch_alter_table("commands") as batch:
        batch.drop_constraint(op.f("ck_commands_acceptance_complete"), type_="check")
        batch.drop_constraint(op.f("ck_commands_override_time"), type_="check")
        batch.create_check_constraint(op.f("ck_commands_acceptance_complete"), accept)
        batch.create_check_constraint(op.f("ck_commands_override_time"), override)

    if connection.dialect.name == "sqlite":
        if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Migration foreign key validation failed")

        # Rebuilding the parent table leaves SQLite's deferred violation counter
        # referring to the dropped table, even though all current FKs validate.
        # Reset only after checking the entire database. FK enforcement stays ON;
        # subsequent writes and the caller's transaction still enforce constraints.
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")
        if was_deferred:
            connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")


def upgrade() -> None:
    """Create voice/suggestion/alert storage and extend command producer invariants."""
    command_checks(NEW_ACCEPT, NEW_OVERRIDE)
    op.create_table(
        "flow_watermarks",
        sa.Column("source_id", sa.String(256), primary_key=True),
        sa.Column("measured_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "voice_requests",
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("process_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime()),
        sa.Column(
            "cmd_id",
            sa.String(36),
            sa.ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
        ),
        sa.Column("status_code", sa.Integer()),
        sa.Column("response", sa.Text()),
        sa.CheckConstraint("state IN ('PROCESSING','COMPLETE')", name="state"),
        sa.CheckConstraint("length(text) BETWEEN 1 AND 4096", name="text_length"),
    )
    op.create_table(
        "suggestions",
        sa.Column("suggestion_id", sa.String(36), primary_key=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("trigger_key", sa.String(256), nullable=False),
        sa.Column(
            "device_id",
            sa.String(128, collation="BINARY").with_variant(
                sa.String(128, collation="C"), "postgresql"
            ),
            sa.ForeignKey("dashboard_devices.device_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("intent", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "decided_by",
            sa.String(36),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
        ),
        sa.Column("decided_at", sa.DateTime()),
        sa.Column(
            "cmd_id",
            sa.String(36),
            sa.ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("reason", sa.String(40)),
        sa.UniqueConstraint("source", "trigger_key", "device_id", "intent"),
        sa.CheckConstraint("source IN ('TEMP_RULE','RECOMMENDER')", name="source"),
        sa.CheckConstraint(
            "status IN ('PENDING','CONFIRMED','DECLINED','EXPIRED','AUTO_DISPATCHED','SKIPPED')",
            name="status",
        ),
        sa.CheckConstraint("expires_at>created_at AND version>=1", name="lifecycle"),
    )
    op.create_table(
        "alerts",
        sa.Column("alert_id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('SECURITY','GATEWAY_OFFLINE','SENSOR_FAULT')", name="kind"
        ),
        sa.CheckConstraint("status IN ('ACTIVE','RESOLVED')", name="status"),
        sa.CheckConstraint(
            "version>=1 AND ((status='ACTIVE' AND resolved_at IS NULL) OR (status='RESOLVED' AND resolved_at IS NOT NULL))",
            name="lifecycle",
        ),
    )
    op.create_index(
        "uq_alerts_active_source",
        "alerts",
        ["kind", "source_id"],
        unique=True,
        sqlite_where=sa.text("status='ACTIVE'"),
        postgresql_where=sa.text("status='ACTIVE'"),
    )
    op.create_table(
        "alarm_outputs",
        sa.Column(
            "gateway_id",
            sa.String(64, collation="BINARY").with_variant(
                sa.String(64, collation="C"), "postgresql"
            ),
            primary_key=True,
        ),
        sa.Column("desired", sa.String(16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("delivered_version", sa.Integer(), nullable=False),
        sa.Column("delivery_status", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("desired IN ('ACTIVE','INACTIVE')", name="desired"),
        sa.CheckConstraint(
            "delivery_status IN ('PENDING','SIMULATED','UNSUPPORTED','UNKNOWN')",
            name="delivery_status",
        ),
        sa.CheckConstraint(
            "version>=1 AND delivered_version>=0 AND delivered_version<=version",
            name="version",
        ),
    )


def downgrade() -> None:
    """Remove this revision only when the explicit disposable-test-database guard allows it."""
    if not context.config.attributes.get("disposable_test_database"):
        raise RuntimeError("Downgrade is restricted to disposable test databases")

    connection = op.get_bind()
    for table in (
        "voice_requests",
        "suggestions",
        "alerts",
        "alarm_outputs",
        "flow_watermarks",
    ):
        if connection.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one():
            raise RuntimeError("Cannot downgrade durable core flow data")

    if connection.execute(
        sa.text("SELECT COUNT(*) FROM commands WHERE command_source!='UI_BUTTON'")
    ).scalar_one():
        raise RuntimeError("Cannot downgrade durable non-manual commands")

    for table in (
        "alarm_outputs",
        "alerts",
        "suggestions",
        "voice_requests",
        "flow_watermarks",
    ):
        op.drop_table(table)

    command_checks(OLD_ACCEPT, OLD_OVERRIDE)
