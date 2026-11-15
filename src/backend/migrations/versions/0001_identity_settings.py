"""Create the identity and settings tables without seeding credentials or settings."""
import sqlalchemy as sa
from alembic import context, op

revision = "0001_identity_settings"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create identity, settings and shared mutation-guard tables."""
    op.create_table(
        "mutation_guard",
        sa.Column("guard_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("initialized_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("guard_id = 1", name=op.f("ck_mutation_guard_singleton")),
        sa.CheckConstraint("revision >= 0", name=op.f("ck_mutation_guard_revision_nonnegative")),
    )
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("username_normalized", sa.String(256, collation="BINARY")
                  .with_variant(sa.String(256, collation="C"), "postgresql"), nullable=False),
        sa.Column("password_hash", sa.String(512), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("username_normalized", name="uq_users_username_normalized"),
        sa.CheckConstraint("role IN ('HOME_USER', 'ADMIN')", name=op.f("ck_users_valid_role")),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_auth_sessions_positive_lifetime")),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_table(
        "system_settings",
        sa.Column("settings_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("automation_mode", sa.String(8), nullable=False),
        sa.Column("temperature_threshold_tenths", sa.Integer(), nullable=False),
        sa.Column(
            "away_mode",
            sa.Boolean(create_constraint=True, name="away_boolean"),
            nullable=False
        ),
        sa.Column(
            "confirm_override_enabled",
            sa.Boolean(create_constraint=True, name="confirm_boolean"),
            nullable=False
        ),
        sa.Column("max_sensor_age_seconds", sa.Integer(), nullable=False),
        sa.Column("suggestion_ttl_seconds", sa.Integer(), nullable=False),
        sa.Column("settings_version", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_by",
            sa.String(36),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("settings_id = 1", name=op.f("ck_system_settings_singleton")),
        sa.CheckConstraint(
            "automation_mode IN ('Suggest', 'Auto')",
            name=op.f("ck_system_settings_valid_mode")
        ),
        sa.CheckConstraint(
            "temperature_threshold_tenths BETWEEN 0 AND 500",
            name=op.f("ck_system_settings_temperature_range")
        ),
        sa.CheckConstraint(
            "max_sensor_age_seconds BETWEEN 1 AND 3600",
            name=op.f("ck_system_settings_sensor_age_range")
        ),
        sa.CheckConstraint(
            "suggestion_ttl_seconds BETWEEN 1 AND 3600",
            name=op.f("ck_system_settings_suggestion_ttl_range")
        ),
        sa.CheckConstraint(
            "settings_version >= 1",
            name=op.f("ck_system_settings_positive_version")
        ),
    )
    op.create_table(
        "gateway_sync_state",
        sa.Column(
            "settings_id",
            sa.Integer(),
            sa.ForeignKey("system_settings.settings_id", ondelete="RESTRICT"),
            primary_key=True, autoincrement=False
        ),
        sa.Column("gateway_id", sa.String(64), nullable=False),
        sa.Column("desired_gateway_version", sa.BigInteger(), nullable=False),
        sa.Column("acknowledged_gateway_version", sa.BigInteger(), nullable=True),
        sa.Column("last_ack_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("settings_id = 1", name=op.f("ck_gateway_sync_state_singleton")),
        sa.CheckConstraint(
            "desired_gateway_version >= 1",
            name=op.f("ck_gateway_sync_state_positive_desired")
        ),
        sa.CheckConstraint("acknowledged_gateway_version IS NULL OR (acknowledged_gateway_version >= 1 AND acknowledged_gateway_version <= desired_gateway_version)", name=op.f("ck_gateway_sync_state_ack_range")),
        sa.CheckConstraint("(acknowledged_gateway_version IS NULL AND last_ack_at IS NULL) OR (acknowledged_gateway_version IS NOT NULL AND last_ack_at IS NOT NULL)", name=op.f("ck_gateway_sync_state_ack_pair")),
    )
    op.execute(sa.text("INSERT INTO mutation_guard (guard_id, revision, initialized_at) VALUES (1, 0, NULL)"))


def downgrade() -> None:
    """Remove this revision only when the explicit disposable-test-database guard allows it."""
    if not context.config.attributes.get("disposable_test_database"):
        raise RuntimeError("Downgrade is restricted to disposable test databases")
    op.drop_table("gateway_sync_state")
    op.drop_table("system_settings")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_table("users")
    op.drop_table("mutation_guard")
