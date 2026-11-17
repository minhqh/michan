"""Permanent command identity/evidence and legacy control handover."""

import sqlalchemy as sa
from alembic import context, op

revision = "0003_device_control"
down_revision = "0002_dashboard"
branch_labels = None
depends_on = None


def identifier_type(size: int = 128) -> sa.String:
    """Use revision-local identifier collation without importing evolving application models."""
    return sa.String(size, collation="BINARY").with_variant(
        sa.String(size, collation="C"), "postgresql"
    )


def upgrade() -> None:
    """Create command, control, dispatch and evidence storage."""
    op.create_table(
        "commands",
        sa.Column("cmd_id", sa.String(length=36), nullable=False, primary_key=True),
        sa.Column("user_id", sa.String(length=36), nullable=True, primary_key=False),
        sa.Column("operation", sa.String(length=32), nullable=True, primary_key=False),
        sa.Column(
            "client_request_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column("content_version", sa.Integer(), nullable=False, primary_key=False),
        sa.Column("canonical_content", sa.Text(), nullable=False, primary_key=False),
        sa.Column("gateway_id", identifier_type(64), nullable=False, primary_key=False),
        sa.Column("device_id", identifier_type(128), nullable=False, primary_key=False),
        sa.Column(
            "device_type", sa.String(length=8), nullable=False, primary_key=False
        ),
        sa.Column(
            "requested_state", sa.String(length=8), nullable=False, primary_key=False
        ),
        sa.Column("intent", sa.String(length=32), nullable=False, primary_key=False),
        sa.Column(
            "command_source", sa.String(length=32), nullable=False, primary_key=False
        ),
        sa.Column(
            "recognition_source",
            sa.String(length=16),
            nullable=False,
            primary_key=False,
        ),
        sa.Column("confidence_score", sa.Float(), nullable=True, primary_key=False),
        sa.Column("raw_text", sa.String(length=4096), nullable=True, primary_key=False),
        sa.Column(
            "suggestion_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column(
            "executed_status", sa.String(length=16), nullable=False, primary_key=False
        ),
        sa.Column("error_code", sa.String(length=32), nullable=True, primary_key=False),
        sa.Column("device_sequence", sa.BigInteger(), nullable=True, primary_key=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, primary_key=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column(
            "dispatch_started_at", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.Column("sent_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column("ack_received_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column("ack_deadline_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column(
            "dispatch_deadline_at", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.Column("unknown_since", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column("result_version", sa.Integer(), nullable=False, primary_key=False),
        sa.Column(
            "override_at_accept", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.CheckConstraint(
            "(accepted_at IS NULL AND device_sequence IS NULL AND override_at_accept IS NULL AND dispatch_deadline_at IS NULL) OR (accepted_at IS NOT NULL AND device_sequence IS NOT NULL AND override_at_accept IS NOT NULL AND dispatch_deadline_at IS NOT NULL)",
            name=op.f("ck_commands_acceptance_complete"),
        ),
        sa.CheckConstraint(
            "accepted_at IS NULL OR accepted_at>=created_at",
            name=op.f("ck_commands_acceptance_time"),
        ),
        sa.CheckConstraint(
            "executed_status NOT IN ('PENDING','UNKNOWN','SUCCEEDED','FAILED') OR accepted_at IS NOT NULL",
            name=op.f("ck_commands_accepted_status"),
        ),
        sa.CheckConstraint(
            "length(client_request_id)=36 AND client_request_id=lower(client_request_id) AND substr(client_request_id,9,1)='-' AND substr(client_request_id,14,1)='-' AND substr(client_request_id,19,1)='-' AND substr(client_request_id,24,1)='-' AND length(replace(client_request_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(client_request_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_commands_client_request_id_uuid"),
        ),
        sa.CheckConstraint(
            "length(cmd_id)=36 AND cmd_id=lower(cmd_id) AND substr(cmd_id,9,1)='-' AND substr(cmd_id,14,1)='-' AND substr(cmd_id,19,1)='-' AND substr(cmd_id,24,1)='-' AND length(replace(cmd_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(cmd_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_commands_cmd_id_uuid"),
        ),
        sa.CheckConstraint(
            "command_source IN ('VOICE','UI_BUTTON','HW_BUTTON','SUGGESTION_CONFIRM','TEMP_RULE','RECOMMENDER','SECURITY','OFFLINE_RULE')",
            name=op.f("ck_commands_command_source"),
        ),
        sa.CheckConstraint(
            "(executed_status IN ('PENDING','UNKNOWN') AND completed_at IS NULL) OR (executed_status IN ('SUCCEEDED','FAILED','REJECTED') AND completed_at IS NOT NULL)",
            name=op.f("ck_commands_completed_status"),
        ),
        sa.CheckConstraint(
            "completed_at IS NULL OR (completed_at>=created_at AND (accepted_at IS NULL OR completed_at>=accepted_at))",
            name=op.f("ck_commands_completion_time"),
        ),
        sa.CheckConstraint(
            "confidence_score IS NULL OR (recognition_source='AI' AND confidence_score BETWEEN 0 AND 1)",
            name=op.f("ck_commands_confidence"),
        ),
        sa.CheckConstraint(
            "content_version=1", name=op.f("ck_commands_content_version")
        ),
        sa.CheckConstraint(
            "device_sequence BETWEEN 1 AND 9223372036854775807 AND device_sequence = CAST(device_sequence AS BIGINT)",
            name=op.f("ck_commands_device_sequence"),
        ),
        sa.CheckConstraint(
            "(dispatch_started_at IS NULL AND ack_deadline_at IS NULL) OR (dispatch_started_at IS NOT NULL AND accepted_at IS NOT NULL AND ack_deadline_at IS NOT NULL)",
            name=op.f("ck_commands_dispatch_complete"),
        ),
        sa.CheckConstraint(
            "dispatch_started_at IS NULL OR dispatch_started_at>=accepted_at",
            name=op.f("ck_commands_dispatch_time"),
        ),
        sa.CheckConstraint(
            "executed_status NOT IN ('SUCCEEDED','FAILED','UNKNOWN') OR dispatch_started_at IS NOT NULL",
            name=op.f("ck_commands_dispatched_status"),
        ),
        sa.CheckConstraint(
            "error_code IN ('GATEWAY_OFFLINE','GATEWAY_UNAVAILABLE','DEVICE_BUSY','DEVICE_RESULT_UNRESOLVED','PRIORITY_BLOCKED','COMMAND_NOT_DISPATCHED','DEVICE_FAILURE','COMMAND_EXPIRED','STORAGE_FULL','CLOCK_UNTRUSTED','ACK_TIMEOUT','GATEWAY_DISCONNECTED','BACKEND_RESTART','TRANSPORT_UNCERTAIN')",
            name=op.f("ck_commands_error_code"),
        ),
        sa.CheckConstraint(
            "executed_status IN ('PENDING','SUCCEEDED','FAILED','REJECTED','UNKNOWN')",
            name=op.f("ck_commands_executed_status"),
        ),
        sa.CheckConstraint(
            "(operation IS NULL AND client_request_id IS NULL) OR (operation IS NOT NULL AND operation='UI_DEVICE_CONTROL' AND user_id IS NOT NULL AND client_request_id IS NOT NULL AND command_source='UI_BUTTON' AND recognition_source='NONE' AND confidence_score IS NULL AND raw_text IS NULL AND suggestion_id IS NULL)",
            name=op.f("ck_commands_http_identity"),
        ),
        sa.CheckConstraint(
            "length(device_id) BETWEEN 1 AND 128 AND length(gateway_id) BETWEEN 1 AND 64",
            name=op.f("ck_commands_identifier_lengths"),
        ),
        sa.CheckConstraint(
            "override_at_accept IS NULL OR override_at_accept>=accepted_at",
            name=op.f("ck_commands_override_time"),
        ),
        sa.CheckConstraint(
            "raw_text IS NULL OR length(raw_text)<=4096",
            name=op.f("ck_commands_raw_text_length"),
        ),
        sa.CheckConstraint(
            "recognition_source IN ('AI','RULE_FALLBACK','CONTEXT','NONE')",
            name=op.f("ck_commands_recognition_source"),
        ),
        sa.CheckConstraint(
            "(executed_status='PENDING' AND result_version=1) OR (executed_status='UNKNOWN' AND result_version=2) OR (executed_status='REJECTED' AND accepted_at IS NULL AND result_version=1) OR (executed_status IN ('SUCCEEDED','FAILED','REJECTED') AND accepted_at IS NOT NULL AND result_version=3)",
            name=op.f("ck_commands_result_version"),
        ),
        sa.CheckConstraint(
            "(executed_status IN ('PENDING','SUCCEEDED') AND error_code IS NULL) OR (executed_status IN ('REJECTED','FAILED','UNKNOWN') AND error_code IS NOT NULL)",
            name=op.f("ck_commands_status_error"),
        ),
        sa.CheckConstraint(
            "length(suggestion_id)=36 AND suggestion_id=lower(suggestion_id) AND substr(suggestion_id,9,1)='-' AND substr(suggestion_id,14,1)='-' AND substr(suggestion_id,19,1)='-' AND substr(suggestion_id,24,1)='-' AND length(replace(suggestion_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(suggestion_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_commands_suggestion_id_uuid"),
        ),
        sa.CheckConstraint(
            "(device_type='FAN' AND ((requested_state='ON' AND intent='TURN_ON_FAN') OR (requested_state='OFF' AND intent='TURN_OFF_FAN'))) OR (device_type='LED' AND ((requested_state='ON' AND intent='TURN_ON_LIGHT') OR (requested_state='OFF' AND intent='TURN_OFF_LIGHT'))) OR (device_type='SERVO' AND ((requested_state='OPEN' AND intent='OPEN_DOOR') OR (requested_state='CLOSED' AND intent='CLOSE_DOOR')))",
            name=op.f("ck_commands_target_intent"),
        ),
        sa.CheckConstraint(
            "(sent_at IS NULL AND ack_received_at IS NULL) OR dispatch_started_at IS NOT NULL",
            name=op.f("ck_commands_transport_requires_dispatch"),
        ),
        sa.CheckConstraint(
            "executed_status!='UNKNOWN' OR unknown_since IS NOT NULL",
            name=op.f("ck_commands_unknown_time"),
        ),
        sa.ForeignKeyConstraint(
            ["gateway_id", "device_id"],
            ["dashboard_devices.gateway_id", "dashboard_devices.device_id"],
            name="fk_commands_gateway_id_dashboard_devices",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_commands_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "device_id", "device_sequence", name="uq_commands_device_sequence"
        ),
        sa.UniqueConstraint("device_id", "cmd_id", name="uq_commands_device_command"),
        sa.UniqueConstraint("suggestion_id", name="uq_commands_suggestion_id"),
        sa.UniqueConstraint(
            "user_id", "operation", "client_request_id", name="uq_commands_user_id"
        ),
    )
    op.create_index(
        "ix_commands_ack_deadline",
        "commands",
        ["ack_deadline_at"],
        unique=False,
        sqlite_where=sa.text(
            "executed_status='PENDING' AND dispatch_started_at IS NOT NULL"
        ),
        postgresql_where=sa.text(
            "executed_status='PENDING' AND dispatch_started_at IS NOT NULL"
        ),
    )
    op.create_index(
        "ix_commands_device_history",
        "commands",
        ["device_id", sa.text("created_at DESC"), sa.text("cmd_id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_commands_history",
        "commands",
        [sa.text("created_at DESC"), sa.text("cmd_id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_commands_owner", "commands", ["user_id", "cmd_id"], unique=False
    )
    op.create_index(
        "ix_commands_status_history",
        "commands",
        ["executed_status", sa.text("created_at DESC"), sa.text("cmd_id DESC")],
        unique=False,
    )
    op.create_index(
        "uq_commands_unresolved_device",
        "commands",
        ["device_id"],
        unique=True,
        sqlite_where=sa.text("executed_status IN ('PENDING','UNKNOWN')"),
        postgresql_where=sa.text("executed_status IN ('PENDING','UNKNOWN')"),
    )
    op.create_table(
        "device_controls",
        sa.Column("device_id", identifier_type(128), nullable=False, primary_key=True),
        sa.Column("gateway_id", identifier_type(64), nullable=False, primary_key=False),
        sa.Column(
            "last_accepted_sequence", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.Column(
            "active_cmd_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column(
            "manual_override_until", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.Column(
            "override_version", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.Column("source_floor", sa.BigInteger(), nullable=False, primary_key=False),
        sa.Column(
            "bound_ledger_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column(
            "highest_source_revision",
            sa.BigInteger(),
            nullable=False,
            primary_key=False,
        ),
        sa.Column(
            "last_sync_version", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.CheckConstraint(
            "length(bound_ledger_id)=36 AND bound_ledger_id=lower(bound_ledger_id) AND substr(bound_ledger_id,9,1)='-' AND substr(bound_ledger_id,14,1)='-' AND substr(bound_ledger_id,19,1)='-' AND substr(bound_ledger_id,24,1)='-' AND length(replace(bound_ledger_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(bound_ledger_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_device_controls_bound_ledger_id_uuid"),
        ),
        sa.CheckConstraint(
            "highest_source_revision BETWEEN 0 AND 9223372036854775807 AND highest_source_revision = CAST(highest_source_revision AS BIGINT)",
            name=op.f("ck_device_controls_highest_source_revision"),
        ),
        sa.CheckConstraint(
            "last_accepted_sequence BETWEEN 0 AND 9223372036854775807 AND last_accepted_sequence = CAST(last_accepted_sequence AS BIGINT)",
            name=op.f("ck_device_controls_last_accepted_sequence"),
        ),
        sa.CheckConstraint(
            "last_sync_version BETWEEN 0 AND 9223372036854775807 AND last_sync_version = CAST(last_sync_version AS BIGINT)",
            name=op.f("ck_device_controls_last_sync_version"),
        ),
        sa.CheckConstraint(
            "override_version BETWEEN 0 AND 9223372036854775807 AND override_version = CAST(override_version AS BIGINT)",
            name=op.f("ck_device_controls_override_version"),
        ),
        sa.CheckConstraint(
            "source_floor BETWEEN 0 AND 9223372036854775807 AND source_floor = CAST(source_floor AS BIGINT)",
            name=op.f("ck_device_controls_source_floor"),
        ),
        sa.CheckConstraint(
            "highest_source_revision>=source_floor",
            name=op.f("ck_device_controls_source_floor_order"),
        ),
        sa.ForeignKeyConstraint(
            ["active_cmd_id"],
            ["commands.cmd_id"],
            name="fk_device_controls_active_cmd_id_commands",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["device_id", "active_cmd_id"],
            ["commands.device_id", "commands.cmd_id"],
            name="fk_device_controls_device_id_commands",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["dashboard_devices.device_id"],
            name="fk_device_controls_device_id_dashboard_devices",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["gateway_id", "device_id"],
            ["dashboard_devices.gateway_id", "dashboard_devices.device_id"],
            name="fk_device_controls_gateway_id_dashboard_devices",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("active_cmd_id", name="uq_device_controls_active_cmd_id"),
    )
    op.create_table(
        "command_dispatches",
        sa.Column("cmd_id", sa.String(length=36), nullable=False, primary_key=True),
        sa.Column(
            "accepted_process_id",
            sa.String(length=36),
            nullable=False,
            primary_key=False,
        ),
        sa.Column(
            "admitted_connection_id",
            sa.String(length=128),
            nullable=False,
            primary_key=False,
        ),
        sa.Column("phase", sa.String(length=16), nullable=False, primary_key=False),
        sa.Column(
            "dispatch_connection_id",
            sa.String(length=128),
            nullable=True,
            primary_key=False,
        ),
        sa.Column(
            "dispatch_process_id",
            sa.String(length=36),
            nullable=True,
            primary_key=False,
        ),
        sa.Column("dispatch_payload", sa.Text(), nullable=True, primary_key=False),
        sa.Column(
            "payload_sha256", sa.String(length=64), nullable=True, primary_key=False
        ),
        sa.Column("marker_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column(
            "closed_reason", sa.String(length=32), nullable=True, primary_key=False
        ),
        sa.CheckConstraint(
            "length(accepted_process_id)=36 AND accepted_process_id=lower(accepted_process_id) AND substr(accepted_process_id,9,1)='-' AND substr(accepted_process_id,14,1)='-' AND substr(accepted_process_id,19,1)='-' AND substr(accepted_process_id,24,1)='-' AND length(replace(accepted_process_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(accepted_process_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_dispatches_accepted_process_id_uuid"),
        ),
        sa.CheckConstraint(
            "closed_reason IN ('GATEWAY_OFFLINE','GATEWAY_UNAVAILABLE','DEVICE_BUSY','DEVICE_RESULT_UNRESOLVED','PRIORITY_BLOCKED','COMMAND_NOT_DISPATCHED','DEVICE_FAILURE','COMMAND_EXPIRED','STORAGE_FULL','CLOCK_UNTRUSTED','ACK_TIMEOUT','GATEWAY_DISCONNECTED','BACKEND_RESTART','TRANSPORT_UNCERTAIN')",
            name=op.f("ck_command_dispatches_closed_reason"),
        ),
        sa.CheckConstraint(
            "length(dispatch_process_id)=36 AND dispatch_process_id=lower(dispatch_process_id) AND substr(dispatch_process_id,9,1)='-' AND substr(dispatch_process_id,14,1)='-' AND substr(dispatch_process_id,19,1)='-' AND substr(dispatch_process_id,24,1)='-' AND length(replace(dispatch_process_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(dispatch_process_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_dispatches_dispatch_process_id_uuid"),
        ),
        sa.CheckConstraint(
            "(marker_at IS NULL AND dispatch_payload IS NULL AND payload_sha256 IS NULL AND dispatch_connection_id IS NULL AND dispatch_process_id IS NULL) OR (marker_at IS NOT NULL AND dispatch_payload IS NOT NULL AND payload_sha256 IS NOT NULL AND dispatch_connection_id IS NOT NULL AND dispatch_process_id IS NOT NULL)",
            name=op.f("ck_command_dispatches_marker_complete"),
        ),
        sa.CheckConstraint(
            "length(payload_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(payload_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_dispatches_payload_digest"),
        ),
        sa.CheckConstraint(
            "phase IN ('NEVER_STARTED','MAY_HAVE_SENT','CLOSED')",
            name=op.f("ck_command_dispatches_phase"),
        ),
        sa.CheckConstraint(
            "(phase='NEVER_STARTED' AND marker_at IS NULL) OR (phase='MAY_HAVE_SENT' AND marker_at IS NOT NULL) OR phase='CLOSED'",
            name=op.f("ck_command_dispatches_phase_marker"),
        ),
        sa.ForeignKeyConstraint(
            ["cmd_id"],
            ["commands.cmd_id"],
            name="fk_command_dispatches_cmd_id_commands",
            ondelete="RESTRICT",
        ),
    )
    op.create_table(
        "command_evidence",
        sa.Column(
            "evidence_id", sa.String(length=36), nullable=False, primary_key=True
        ),
        sa.Column("cmd_id", sa.String(length=36), nullable=False, primary_key=False),
        sa.Column("gateway_id", identifier_type(64), nullable=False, primary_key=False),
        sa.Column("device_id", identifier_type(128), nullable=False, primary_key=False),
        sa.Column(
            "device_sequence", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.Column("ledger_id", sa.String(length=36), nullable=False, primary_key=False),
        sa.Column("kind", sa.String(length=16), nullable=False, primary_key=False),
        sa.Column("canonical_original", sa.Text(), nullable=False, primary_key=False),
        sa.Column(
            "content_sha256", sa.String(length=64), nullable=False, primary_key=False
        ),
        sa.Column("source_revision", sa.BigInteger(), nullable=True, primary_key=False),
        sa.Column(
            "original_connection_id",
            sa.String(length=128),
            nullable=False,
            primary_key=False,
        ),
        sa.Column(
            "original_received_at", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.Column("applied_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column(
            "clock_quality", sa.String(length=16), nullable=False, primary_key=False
        ),
        sa.Column(
            "first_be_received_at", sa.DateTime(), nullable=False, primary_key=False
        ),
        sa.Column(
            "forwarding_connection_id",
            sa.String(length=128),
            nullable=False,
            primary_key=False,
        ),
        sa.Column("outcome", sa.String(length=16), nullable=False, primary_key=False),
        sa.Column(
            "confirmed_state", sa.String(length=8), nullable=True, primary_key=False
        ),
        sa.Column("error_code", sa.String(length=32), nullable=True, primary_key=False),
        sa.Column(
            "durably_stored_at", sa.DateTime(), nullable=False, primary_key=False
        ),
        sa.Column(
            "backend_committed_at", sa.DateTime(), nullable=False, primary_key=False
        ),
        sa.CheckConstraint(
            "clock_quality IN ('TRUSTED','UNTRUSTED','ABSENT')",
            name=op.f("ck_command_evidence_clock_quality"),
        ),
        sa.CheckConstraint(
            "length(content_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(content_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''", name=op.f("ck_command_evidence_content_digest")
        ),
        sa.CheckConstraint(
            "device_sequence BETWEEN 1 AND 9223372036854775807 AND device_sequence = CAST(device_sequence AS BIGINT)",
            name=op.f("ck_command_evidence_device_sequence"),
        ),
        sa.CheckConstraint(
            "error_code IN ('GATEWAY_OFFLINE','GATEWAY_UNAVAILABLE','DEVICE_BUSY','DEVICE_RESULT_UNRESOLVED','PRIORITY_BLOCKED','COMMAND_NOT_DISPATCHED','DEVICE_FAILURE','COMMAND_EXPIRED','STORAGE_FULL','CLOCK_UNTRUSTED','ACK_TIMEOUT','GATEWAY_DISCONNECTED','BACKEND_RESTART','TRANSPORT_UNCERTAIN')",
            name=op.f("ck_command_evidence_error_code"),
        ),
        sa.CheckConstraint(
            "length(evidence_id)=36 AND evidence_id=lower(evidence_id) AND substr(evidence_id,9,1)='-' AND substr(evidence_id,14,1)='-' AND substr(evidence_id,19,1)='-' AND substr(evidence_id,24,1)='-' AND length(replace(evidence_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(evidence_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_evidence_evidence_id_uuid"),
        ),
        sa.CheckConstraint(
            "(kind='MICROBIT_ACK' AND source_revision IS NOT NULL AND ((outcome='APPLIED' AND confirmed_state IN ('ON','OFF','OPEN','CLOSED') AND confirmed_state IS NOT NULL AND error_code IS NULL) OR (outcome='FAILED' AND confirmed_state IS NULL AND error_code IS NOT NULL AND error_code='DEVICE_FAILURE'))) OR (kind='NEVER_FORWARDED' AND outcome='NEVER_FORWARDED' AND source_revision IS NULL AND confirmed_state IS NULL AND applied_at IS NULL AND original_received_at IS NULL AND error_code IS NOT NULL AND error_code IN ('COMMAND_EXPIRED','PRIORITY_BLOCKED','STORAGE_FULL','CLOCK_UNTRUSTED'))",
            name=op.f("ck_command_evidence_evidence_shape"),
        ),
        sa.CheckConstraint(
            "kind IN ('MICROBIT_ACK','NEVER_FORWARDED')",
            name=op.f("ck_command_evidence_kind"),
        ),
        sa.CheckConstraint(
            "length(ledger_id)=36 AND ledger_id=lower(ledger_id) AND substr(ledger_id,9,1)='-' AND substr(ledger_id,14,1)='-' AND substr(ledger_id,19,1)='-' AND substr(ledger_id,24,1)='-' AND length(replace(ledger_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(ledger_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_evidence_ledger_id_uuid"),
        ),
        sa.CheckConstraint(
            "outcome IN ('APPLIED','FAILED','NEVER_FORWARDED')",
            name=op.f("ck_command_evidence_outcome"),
        ),
        sa.CheckConstraint(
            "source_revision BETWEEN 1 AND 9223372036854775807 AND source_revision = CAST(source_revision AS BIGINT)",
            name=op.f("ck_command_evidence_source_revision"),
        ),
        sa.ForeignKeyConstraint(
            ["cmd_id"],
            ["commands.cmd_id"],
            name="fk_command_evidence_cmd_id_commands",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["gateway_id", "device_id"],
            ["dashboard_devices.gateway_id", "dashboard_devices.device_id"],
            name="fk_command_evidence_gateway_id_dashboard_devices",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("cmd_id", "kind", name="uq_command_evidence_cmd_id"),
        sa.UniqueConstraint(
            "gateway_id",
            "device_id",
            "ledger_id",
            "source_revision",
            name="uq_command_evidence_gateway_id",
        ),
    )
    op.create_index(
        "ix_command_evidence_command", "command_evidence", ["cmd_id"], unique=False
    )
    op.create_index(
        "ix_command_evidence_received",
        "command_evidence",
        ["first_be_received_at"],
        unique=False,
    )
    op.create_table(
        "command_reconciliations",
        sa.Column("cmd_id", sa.String(length=36), nullable=False, primary_key=True),
        sa.Column("query_id", sa.String(length=36), nullable=True, primary_key=False),
        sa.Column("query_started_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column("query_deadline_at", sa.DateTime(), nullable=True, primary_key=False),
        sa.Column(
            "next_query_not_before", sa.DateTime(), nullable=True, primary_key=False
        ),
        sa.Column(
            "query_process_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column(
            "query_connection_id",
            sa.String(length=128),
            nullable=True,
            primary_key=False,
        ),
        sa.Column(
            "last_outcome", sa.String(length=16), nullable=True, primary_key=False
        ),
        sa.CheckConstraint(
            "last_outcome IN ('EVIDENCE','UNRESOLVED','NOT_SEEN','TIMEOUT')",
            name=op.f("ck_command_reconciliations_last_outcome"),
        ),
        sa.CheckConstraint(
            "length(query_id)=36 AND query_id=lower(query_id) AND substr(query_id,9,1)='-' AND substr(query_id,14,1)='-' AND substr(query_id,19,1)='-' AND substr(query_id,24,1)='-' AND length(replace(query_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(query_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_reconciliations_query_id_uuid"),
        ),
        sa.CheckConstraint(
            "length(query_process_id)=36 AND query_process_id=lower(query_process_id) AND substr(query_process_id,9,1)='-' AND substr(query_process_id,14,1)='-' AND substr(query_process_id,19,1)='-' AND substr(query_process_id,24,1)='-' AND length(replace(query_process_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(query_process_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_reconciliations_query_process_id_uuid"),
        ),
        sa.ForeignKeyConstraint(
            ["cmd_id"],
            ["commands.cmd_id"],
            name="fk_command_reconciliations_cmd_id_commands",
            ondelete="RESTRICT",
        ),
    )
    op.create_table(
        "command_diagnostics",
        sa.Column(
            "diagnostic_id", sa.String(length=36), nullable=False, primary_key=True
        ),
        sa.Column("received_at", sa.DateTime(), nullable=False, primary_key=False),
        sa.Column("reason", sa.String(length=32), nullable=False, primary_key=False),
        sa.Column("cmd_id", sa.String(length=36), nullable=True, primary_key=False),
        sa.Column("gateway_id", identifier_type(64), nullable=True, primary_key=False),
        sa.Column("device_id", identifier_type(128), nullable=True, primary_key=False),
        sa.Column(
            "evidence_id", sa.String(length=36), nullable=True, primary_key=False
        ),
        sa.Column(
            "canonical_sha256", sa.String(length=64), nullable=True, primary_key=False
        ),
        sa.CheckConstraint(
            "length(diagnostic_id)=36 AND diagnostic_id=lower(diagnostic_id) AND substr(diagnostic_id,9,1)='-' AND substr(diagnostic_id,14,1)='-' AND substr(diagnostic_id,19,1)='-' AND substr(diagnostic_id,24,1)='-' AND length(replace(diagnostic_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(diagnostic_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_command_diagnostics_diagnostic_id_uuid"),
        ),
        sa.CheckConstraint(
            "reason IN ('INVALID_EVIDENCE','EVIDENCE_CONFLICT','REVISION_CONFLICT','LEDGER_MISMATCH','CLOCK_ANOMALY','STALE_SESSION','INVALID_ALERT','DATA_INTEGRITY_ERROR')",
            name=op.f("ck_command_diagnostics_reason"),
        ),
    )
    op.create_table(
        "led_alert_observations",
        sa.Column("device_id", identifier_type(128), nullable=False, primary_key=True),
        sa.Column("gateway_id", identifier_type(64), nullable=False, primary_key=False),
        sa.Column("ledger_id", sa.String(length=36), nullable=False, primary_key=False),
        sa.Column(
            "source_revision", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.Column("state", sa.String(length=8), nullable=False, primary_key=False),
        sa.Column("reasons", sa.Text(), nullable=False, primary_key=False),
        sa.Column("sync_id", sa.String(length=36), nullable=False, primary_key=False),
        sa.Column(
            "forwarding_connection_id",
            sa.String(length=128),
            nullable=False,
            primary_key=False,
        ),
        sa.Column(
            "process_id", sa.String(length=36), nullable=False, primary_key=False
        ),
        sa.Column(
            "report_sequence", sa.BigInteger(), nullable=False, primary_key=False
        ),
        sa.Column("observed_at", sa.DateTime(), nullable=False, primary_key=False),
        sa.Column("received_at", sa.DateTime(), nullable=False, primary_key=False),
        sa.Column("valid_until", sa.DateTime(), nullable=False, primary_key=False),
        sa.Column(
            "clock_status", sa.String(length=16), nullable=False, primary_key=False
        ),
        sa.Column(
            "semantic_sha256", sa.String(length=64), nullable=False, primary_key=False
        ),
        sa.CheckConstraint(
            "clock_status IN ('TRUSTED','UNTRUSTED')",
            name=op.f("ck_led_alert_observations_clock_status"),
        ),
        sa.CheckConstraint(
            "length(ledger_id)=36 AND ledger_id=lower(ledger_id) AND substr(ledger_id,9,1)='-' AND substr(ledger_id,14,1)='-' AND substr(ledger_id,19,1)='-' AND substr(ledger_id,24,1)='-' AND length(replace(ledger_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(ledger_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_led_alert_observations_ledger_id_uuid"),
        ),
        sa.CheckConstraint(
            "length(process_id)=36 AND process_id=lower(process_id) AND substr(process_id,9,1)='-' AND substr(process_id,14,1)='-' AND substr(process_id,19,1)='-' AND substr(process_id,24,1)='-' AND length(replace(process_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(process_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_led_alert_observations_process_id_uuid"),
        ),
        sa.CheckConstraint(
            "report_sequence BETWEEN 1 AND 9223372036854775807 AND report_sequence = CAST(report_sequence AS BIGINT)",
            name=op.f("ck_led_alert_observations_report_sequence"),
        ),
        sa.CheckConstraint(
            "length(semantic_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(semantic_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_led_alert_observations_semantic_digest"),
        ),
        sa.CheckConstraint(
            "source_revision BETWEEN 1 AND 9223372036854775807 AND source_revision = CAST(source_revision AS BIGINT)",
            name=op.f("ck_led_alert_observations_source_revision"),
        ),
        sa.CheckConstraint(
            "state IN ('ACTIVE','INACTIVE','UNKNOWN')",
            name=op.f("ck_led_alert_observations_state"),
        ),
        sa.CheckConstraint(
            "(state IN ('INACTIVE','UNKNOWN') AND reasons='[]') OR (state='ACTIVE' AND reasons IN ('[\"DISCONNECT\"]','[\"SECURITY\"]','[\"DISCONNECT\",\"SECURITY\"]'))",
            name=op.f("ck_led_alert_observations_state_reasons"),
        ),
        sa.CheckConstraint(
            "length(sync_id)=36 AND sync_id=lower(sync_id) AND substr(sync_id,9,1)='-' AND substr(sync_id,14,1)='-' AND substr(sync_id,19,1)='-' AND substr(sync_id,24,1)='-' AND length(replace(sync_id,'-',''))=32 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(sync_id,'-',''),'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name=op.f("ck_led_alert_observations_sync_id_uuid"),
        ),
        sa.ForeignKeyConstraint(
            ["gateway_id", "device_id"],
            ["dashboard_devices.gateway_id", "dashboard_devices.device_id"],
            name="fk_led_alert_observations_gateway_id_dashboard_devices",
            ondelete="RESTRICT",
        ),
    )

    with op.batch_alter_table("device_confirmed_observations") as batch:
        batch.drop_constraint(
            op.f("ck_device_confirmed_observations_source_kind"), type_="check"
        )
        batch.create_check_constraint(
            op.f("ck_device_confirmed_observations_source_kind"),
            "source_kind IN ('DRAFT_MOCK','FUTURE_VERIFIED','COMMAND_ACK')",
        )
        batch.add_column(
            sa.Column(
                "observed_time_source",
                sa.String(16),
                nullable=False,
                server_default="LEGACY",
            )
        )
        batch.create_check_constraint(
            op.f("ck_device_confirmed_observations_observed_time_source"),
            "observed_time_source IN ('SOURCE_APPLIED','BACKEND_RECEIVED','LEGACY')",
        )
    op.execute(
        sa.text("""INSERT INTO device_controls
        (device_id,gateway_id,last_accepted_sequence,active_cmd_id,manual_override_until,
         override_version,source_floor,bound_ledger_id,highest_source_revision,last_sync_version)
        SELECT d.device_id,d.gateway_id,0,NULL,o.manual_override_until,
               CASE WHEN o.manual_override_until IS NULL THEN 0 ELSE 1 END,
               COALESCE(o.source_revision,0),NULL,COALESCE(o.source_revision,0),0
        FROM dashboard_devices d LEFT JOIN device_confirmed_observations o ON o.device_id=d.device_id""")
    )


def downgrade() -> None:
    """Remove this revision only when the explicit disposable-test-database guard allows it."""
    if not context.config.attributes.get("disposable_test_database"):
        raise RuntimeError("Downgrade is restricted to disposable test databases")

    connection = op.get_bind()
    for table in (
        "commands",
        "command_dispatches",
        "command_evidence",
        "command_reconciliations",
        "command_diagnostics",
        "led_alert_observations",
    ):
        if connection.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one():
            raise RuntimeError(
                "Cannot downgrade durable command data; retain ledger and use a compatible backup"
            )

    if connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM device_controls WHERE bound_ledger_id IS NOT NULL OR active_cmd_id IS NOT NULL OR last_accepted_sequence<>0 OR last_sync_version<>0"
        )
    ).scalar_one():
        raise RuntimeError("Cannot downgrade durable control bindings")

    if connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM device_confirmed_observations WHERE source_kind='COMMAND_ACK'"
        )
    ).scalar_one():
        raise RuntimeError("Cannot downgrade durable command observations")

    with op.batch_alter_table("device_confirmed_observations") as batch:
        batch.drop_constraint(
            op.f("ck_device_confirmed_observations_source_kind"), type_="check"
        )
        batch.drop_constraint(
            op.f("ck_device_confirmed_observations_observed_time_source"), type_="check"
        )
        batch.drop_column("observed_time_source")
        batch.create_check_constraint(
            op.f("ck_device_confirmed_observations_source_kind"),
            "source_kind IN ('DRAFT_MOCK','FUTURE_VERIFIED')",
        )

    for table in (
        "led_alert_observations",
        "command_diagnostics",
        "command_reconciliations",
        "command_evidence",
        "command_dispatches",
        "device_controls",
        "commands",
    ):
        op.drop_table(table)
