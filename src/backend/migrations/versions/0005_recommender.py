"""Preserve command origin while adding group decisions and durable AI schedules."""

import sqlalchemy as sa
from alembic import context, op

revision = "0005_recommender"
down_revision = "0004_core_flows"
branch_labels = depends_on = None
APPROVAL_CHECK = "approval_mode IN ('DIRECT','AUTOMATIC','CONFIRMED')"
CONFIRMATION_CHECK = "approval_mode!='CONFIRMED' OR (user_id IS NOT NULL AND suggestion_id IS NOT NULL AND recognition_source='CONTEXT' AND command_source IN ('RECOMMENDER','SUGGESTION_CONFIRM'))"


def upgrade() -> None:
    """Extend existing data without rewriting historical command sources."""
    connection = op.get_bind()
    deferred = None
    if connection.dialect.name == "sqlite":
        deferred = connection.exec_driver_sql("PRAGMA defer_foreign_keys").scalar_one()
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    with op.batch_alter_table("commands") as batch:
        batch.drop_constraint(op.f("uq_commands_suggestion_id"), type_="unique")
        batch.create_unique_constraint("uq_commands_suggestion_device", ["suggestion_id", "device_id"])
        batch.add_column(sa.Column("approval_mode", sa.String(12), nullable=False,
                                   server_default="DIRECT"))
        batch.create_check_constraint("approval_mode", APPROVAL_CHECK)
        batch.create_check_constraint("confirmation_provenance", CONFIRMATION_CHECK)
    connection.execute(sa.text(
        "UPDATE commands SET approval_mode='AUTOMATIC' WHERE command_source IN ('TEMP_RULE','RECOMMENDER')"))
    connection.execute(sa.text(
        "UPDATE commands SET approval_mode='CONFIRMED' WHERE command_source='SUGGESTION_CONFIRM' AND user_id IS NOT NULL AND suggestion_id IS NOT NULL AND recognition_source='CONTEXT'"))
    with op.batch_alter_table("suggestions") as batch:
        batch.add_column(sa.Column("recommendation_payload", sa.Text()))
        batch.add_column(sa.Column("action_results", sa.Text()))
    op.create_table(
        "recommendation_rules",
        sa.Column("rule_key", sa.String(64), primary_key=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("valid_until", sa.DateTime(), nullable=False),
        sa.Column("cooldown_until", sa.DateTime()),
        sa.Column("next_due_at", sa.DateTime()),
        sa.Column("last_occurrence_date", sa.String(10)),
        sa.CheckConstraint("generation>=0", name="generation"),
        sa.CheckConstraint("rank BETWEEN 1 AND 10", name="rank"),
    )
    op.create_index("ix_recommendation_rules_next_due_at", "recommendation_rules", ["next_due_at"])
    op.create_index("ix_command_evidence_applied_at", "command_evidence", ["applied_at"])
    if deferred is not None:
        if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Migration foreign key validation failed")
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")
        if deferred:
            connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")


def downgrade() -> None:
    """Allow old migration tests only when no recommendation data would be lost."""
    if not context.config.attributes.get("disposable_test_database"):
        raise RuntimeError("Downgrade is restricted to disposable test databases")
    connection = op.get_bind()
    for query in (
        "SELECT COUNT(*) FROM recommendation_rules",
        "SELECT COUNT(*) FROM suggestions WHERE recommendation_payload IS NOT NULL OR action_results IS NOT NULL",
        "SELECT COUNT(*) FROM commands WHERE command_source='RECOMMENDER' AND approval_mode='CONFIRMED'",
        "SELECT COUNT(*) FROM (SELECT suggestion_id FROM commands WHERE suggestion_id IS NOT NULL GROUP BY suggestion_id HAVING COUNT(*)>1) AS groups_present",
    ):
        if connection.scalar(sa.text(query)):
            raise RuntimeError("Cannot downgrade durable recommendation data")
    deferred = None
    if connection.dialect.name == "sqlite":
        deferred = connection.exec_driver_sql("PRAGMA defer_foreign_keys").scalar_one()
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    op.drop_index("ix_command_evidence_applied_at", table_name="command_evidence")
    op.drop_table("recommendation_rules")
    with op.batch_alter_table("suggestions") as batch:
        batch.drop_column("recommendation_payload")
        batch.drop_column("action_results")
    with op.batch_alter_table("commands") as batch:
        batch.drop_constraint(op.f("ck_commands_approval_mode"), type_="check")
        batch.drop_constraint(op.f("ck_commands_confirmation_provenance"), type_="check")
        batch.drop_constraint("uq_commands_suggestion_device", type_="unique")
        batch.create_unique_constraint(op.f("uq_commands_suggestion_id"), ["suggestion_id"])
        batch.drop_column("approval_mode")
    if deferred is not None:
        if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Migration foreign key validation failed")
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")
        if deferred:
            connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
