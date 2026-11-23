"""Permanent command identities, evidence and per-device control state."""

from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime
from michan_backend.dashboard.models import identifier_type

# Maximum 64-bit number.
MAX_COUNTER = 9223372036854775807
ERRORS = (
    "GATEWAY_OFFLINE",
    "GATEWAY_UNAVAILABLE",
    "DEVICE_BUSY",
    "DEVICE_RESULT_UNRESOLVED",
    "PRIORITY_BLOCKED",
    "COMMAND_NOT_DISPATCHED",
    "DEVICE_FAILURE",
    "COMMAND_EXPIRED",
    "STORAGE_FULL",
    "CLOCK_UNTRUSTED",
    "ACK_TIMEOUT",
    "GATEWAY_DISCONNECTED",
    "BACKEND_RESTART",
    "TRANSPORT_UNCERTAIN",
)


def enum_check(column: str, values: Iterable[str]) -> CheckConstraint:
    """Build a named SQL constraint for a closed set of trusted schema values."""
    return CheckConstraint(
        f"{column} IN ({','.join(repr(v) for v in values)})", name=column
    )


def counter_check(column: str, minimum: int = 0) -> CheckConstraint:
    """Require an integral counter within the supported signed 64-bit range."""
    return CheckConstraint(
        f"{column} BETWEEN {minimum} AND {MAX_COUNTER} AND {column} = CAST({column} AS BIGINT)",
        name=column,
    )


def uuid_check(column: str) -> CheckConstraint:
    """Enforce canonical lowercase UUID storage on both database engines."""
    remaining = f"replace({column},'-','')"
    for digit in "0123456789abcdef":
        remaining = f"replace({remaining},'{digit}','')"

    return CheckConstraint(
        f"length({column})=36 AND {column}=lower({column}) AND substr({column},9,1)='-' AND substr({column},14,1)='-' AND substr({column},19,1)='-' AND substr({column},24,1)='-' AND length(replace({column},'-',''))=32 AND {remaining}=''",
        name=column + "_uuid",
    )


def device_fk() -> ForeignKeyConstraint:
    """Bind command records to a provisioned Gateway/device pair without cascades."""
    return ForeignKeyConstraint(
        ["gateway_id", "device_id"],
        ["dashboard_devices.gateway_id", "dashboard_devices.device_id"],
        ondelete="RESTRICT",
    )


class Command(Base):
    """Permanent command identity, provenance, outcome and lifecycle timestamps."""
    __tablename__ = "commands"
    __table_args__ = (
        device_fk(),
        UniqueConstraint("user_id", "operation", "client_request_id"),
        UniqueConstraint(
            "device_id",
            "device_sequence",
            name="uq_commands_device_sequence"
        ),
        UniqueConstraint("device_id", "cmd_id", name="uq_commands_device_command"),
        UniqueConstraint("suggestion_id", "device_id", name="uq_commands_suggestion_device"),
        CheckConstraint("approval_mode IN ('DIRECT','AUTOMATIC','CONFIRMED')", name="approval_mode"),
        CheckConstraint(
            "approval_mode!='CONFIRMED' OR (user_id IS NOT NULL AND suggestion_id IS NOT NULL AND recognition_source='CONTEXT' AND command_source IN ('RECOMMENDER','SUGGESTION_CONFIRM'))",
            name="confirmation_provenance",
        ),
        uuid_check("cmd_id"),
        uuid_check("client_request_id"),
        uuid_check("suggestion_id"),
        CheckConstraint("content_version=1", name="content_version"),
        CheckConstraint(
            "length(device_id) BETWEEN 1 AND 128 AND length(gateway_id) BETWEEN 1 AND 64",
            name="identifier_lengths",
        ),
        CheckConstraint(
            "(device_type='FAN' AND ((requested_state='ON' AND intent='TURN_ON_FAN') OR (requested_state='OFF' AND intent='TURN_OFF_FAN'))) OR (device_type='LED' AND ((requested_state='ON' AND intent='TURN_ON_LIGHT') OR (requested_state='OFF' AND intent='TURN_OFF_LIGHT'))) OR (device_type='SERVO' AND ((requested_state='OPEN' AND intent='OPEN_DOOR') OR (requested_state='CLOSED' AND intent='CLOSE_DOOR')))",
            name="target_intent",
        ),
        enum_check(
            "command_source",
            (
                "VOICE",
                "UI_BUTTON",
                "HW_BUTTON",
                "SUGGESTION_CONFIRM",
                "TEMP_RULE",
                "RECOMMENDER",
                "SECURITY",
                "OFFLINE_RULE",
            ),
        ),
        enum_check("recognition_source", ("AI", "RULE_FALLBACK", "CONTEXT", "NONE")),
        enum_check(
            "executed_status",
            ("PENDING", "SUCCEEDED", "FAILED", "REJECTED", "UNKNOWN")
        ),
        enum_check("error_code", ERRORS),
        CheckConstraint(
            "(operation IS NULL AND client_request_id IS NULL) OR (operation IS NOT NULL AND operation='UI_DEVICE_CONTROL' AND user_id IS NOT NULL AND client_request_id IS NOT NULL AND command_source='UI_BUTTON' AND recognition_source='NONE' AND confidence_score IS NULL AND raw_text IS NULL AND suggestion_id IS NULL)",
            name="http_identity",
        ),
        CheckConstraint(
            "confidence_score IS NULL OR (recognition_source='AI' AND confidence_score BETWEEN 0 AND 1)",
            name="confidence",
        ),
        CheckConstraint(
            "raw_text IS NULL OR length(raw_text)<=4096",
            name="raw_text_length"
        ),
        counter_check("device_sequence", 1),
        CheckConstraint(
            "(accepted_at IS NULL AND device_sequence IS NULL AND override_at_accept IS NULL AND dispatch_deadline_at IS NULL) OR (accepted_at IS NOT NULL AND device_sequence IS NOT NULL AND dispatch_deadline_at IS NOT NULL AND (command_source NOT IN ('UI_BUTTON','VOICE','HW_BUTTON') OR override_at_accept IS NOT NULL))",
            name="acceptance_complete",
        ),
        CheckConstraint(
            "executed_status NOT IN ('PENDING','UNKNOWN','SUCCEEDED','FAILED') OR accepted_at IS NOT NULL",
            name="accepted_status",
        ),
        CheckConstraint(
            "executed_status NOT IN ('SUCCEEDED','FAILED','UNKNOWN') OR dispatch_started_at IS NOT NULL",
            name="dispatched_status",
        ),
        CheckConstraint(
            "(dispatch_started_at IS NULL AND ack_deadline_at IS NULL) OR (dispatch_started_at IS NOT NULL AND accepted_at IS NOT NULL AND ack_deadline_at IS NOT NULL)",
            name="dispatch_complete",
        ),
        CheckConstraint(
            "(sent_at IS NULL AND ack_received_at IS NULL) OR dispatch_started_at IS NOT NULL",
            name="transport_requires_dispatch",
        ),
        CheckConstraint(
            "(executed_status IN ('PENDING','SUCCEEDED') AND error_code IS NULL) OR (executed_status IN ('REJECTED','FAILED','UNKNOWN') AND error_code IS NOT NULL)",
            name="status_error",
        ),
        CheckConstraint(
            "(executed_status IN ('PENDING','UNKNOWN') AND completed_at IS NULL) OR (executed_status IN ('SUCCEEDED','FAILED','REJECTED') AND completed_at IS NOT NULL)",
            name="completed_status",
        ),
        CheckConstraint(
            "executed_status!='UNKNOWN' OR unknown_since IS NOT NULL",
            name="unknown_time",
        ),
        CheckConstraint(
            "(executed_status='PENDING' AND result_version=1) OR (executed_status='UNKNOWN' AND result_version=2) OR (executed_status='REJECTED' AND accepted_at IS NULL AND result_version=1) OR (executed_status IN ('SUCCEEDED','FAILED','REJECTED') AND accepted_at IS NOT NULL AND result_version=3)",
            name="result_version",
        ),
        CheckConstraint(
            "accepted_at IS NULL OR accepted_at>=created_at",
            name="acceptance_time"
        ),
        CheckConstraint(
            "completed_at IS NULL OR (completed_at>=created_at AND (accepted_at IS NULL OR completed_at>=accepted_at))",
            name="completion_time",
        ),
        CheckConstraint(
            "dispatch_started_at IS NULL OR dispatch_started_at>=accepted_at",
            name="dispatch_time",
        ),
        CheckConstraint(
            "command_source NOT IN ('UI_BUTTON','VOICE','HW_BUTTON') OR override_at_accept IS NULL OR override_at_accept>=accepted_at",
            name="override_time",
        ),
    )

    cmd_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT")
    )
    operation: Mapped[str | None] = mapped_column(String(32))
    client_request_id: Mapped[str | None] = mapped_column(String(36))
    content_version: Mapped[int] = mapped_column(Integer)
    canonical_content: Mapped[str] = mapped_column(Text)
    gateway_id: Mapped[str] = mapped_column(identifier_type(64))
    device_id: Mapped[str] = mapped_column(identifier_type())
    device_type: Mapped[str] = mapped_column(String(8))
    requested_state: Mapped[str] = mapped_column(String(8))
    intent: Mapped[str] = mapped_column(String(32))
    command_source: Mapped[str] = mapped_column(String(32))
    approval_mode: Mapped[str] = mapped_column(String(12), default="DIRECT", server_default="DIRECT")
    recognition_source: Mapped[str] = mapped_column(String(16))
    confidence_score: Mapped[float | None] = mapped_column(Float)
    raw_text: Mapped[str | None] = mapped_column(String(4096))
    suggestion_id: Mapped[str | None] = mapped_column(String(36))
    executed_status: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32))
    device_sequence: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    dispatch_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ack_received_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ack_deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    dispatch_deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    unknown_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    result_version: Mapped[int] = mapped_column(Integer)
    override_at_accept: Mapped[datetime | None] = mapped_column(UTCDateTime)


class DeviceControl(Base):
    """Per-device sequencing, active-command ownership and manual-override state."""
    __tablename__ = "device_controls"
    __table_args__ = (
        device_fk(),
        ForeignKeyConstraint(
            ["device_id", "active_cmd_id"],
            ["commands.device_id", "commands.cmd_id"],
            ondelete="RESTRICT",
        ),
        counter_check("last_accepted_sequence"),
        counter_check("override_version"),
        counter_check("source_floor"),
        counter_check("highest_source_revision"),
        counter_check("last_sync_version"),
        uuid_check("bound_ledger_id"),
        CheckConstraint(
            "highest_source_revision>=source_floor",
            name="source_floor_order"
        ),
    )

    device_id: Mapped[str] = mapped_column(
        identifier_type(),
        ForeignKey("dashboard_devices.device_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    gateway_id: Mapped[str] = mapped_column(identifier_type(64))
    last_accepted_sequence: Mapped[int] = mapped_column(BigInteger)
    active_cmd_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
        unique=True
    )
    manual_override_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    override_version: Mapped[int] = mapped_column(BigInteger)
    source_floor: Mapped[int] = mapped_column(BigInteger)
    bound_ledger_id: Mapped[str | None] = mapped_column(String(36))
    highest_source_revision: Mapped[int] = mapped_column(BigInteger)
    last_sync_version: Mapped[int] = mapped_column(BigInteger)


class CommandDispatch(Base):
    """Durable first-send marker and exact payload used to assess restart uncertainty."""
    __tablename__ = "command_dispatches"
    __table_args__ = (
        uuid_check("accepted_process_id"),
        uuid_check("dispatch_process_id"),
        enum_check("phase", ("NEVER_STARTED", "MAY_HAVE_SENT", "CLOSED")),
        enum_check("closed_reason", ERRORS),
        CheckConstraint(
            "(marker_at IS NULL AND dispatch_payload IS NULL AND payload_sha256 IS NULL AND dispatch_connection_id IS NULL AND dispatch_process_id IS NULL) OR (marker_at IS NOT NULL AND dispatch_payload IS NOT NULL AND payload_sha256 IS NOT NULL AND dispatch_connection_id IS NOT NULL AND dispatch_process_id IS NOT NULL)",
            name="marker_complete",
        ),
        CheckConstraint(
            "(phase='NEVER_STARTED' AND marker_at IS NULL) OR (phase='MAY_HAVE_SENT' AND marker_at IS NOT NULL) OR phase='CLOSED'",
            name="phase_marker",
        ),
        CheckConstraint(
            "length(payload_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(payload_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name="payload_digest",
        ),
    )

    cmd_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
        primary_key=True
    )
    accepted_process_id: Mapped[str] = mapped_column(String(36))
    admitted_connection_id: Mapped[str] = mapped_column(String(128))
    phase: Mapped[str] = mapped_column(String(16))
    dispatch_connection_id: Mapped[str | None] = mapped_column(String(128))
    dispatch_process_id: Mapped[str | None] = mapped_column(String(36))
    dispatch_payload: Mapped[str | None] = mapped_column(Text)
    payload_sha256: Mapped[str | None] = mapped_column(String(64))
    marker_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_reason: Mapped[str | None] = mapped_column(String(32))


class CommandEvidence(Base):
    """Immutable canonical original evidence used to settle a command once."""
    __tablename__ = "command_evidence"
    __table_args__ = (
        device_fk(),
        UniqueConstraint("cmd_id", "kind"),
        UniqueConstraint("gateway_id", "device_id", "ledger_id", "source_revision"),
        uuid_check("evidence_id"),
        uuid_check("ledger_id"),
        counter_check("source_revision", 1),
        counter_check("device_sequence", 1),
        enum_check("kind", ("MICROBIT_ACK", "NEVER_FORWARDED")),
        enum_check("outcome", ("APPLIED", "FAILED", "NEVER_FORWARDED")),
        enum_check("clock_quality", ("TRUSTED", "UNTRUSTED", "ABSENT")),
        enum_check("error_code", ERRORS),
        CheckConstraint(
            "length(content_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(content_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name="content_digest",
        ),
        CheckConstraint(
            "(kind='MICROBIT_ACK' AND source_revision IS NOT NULL AND ((outcome='APPLIED' AND confirmed_state IN ('ON','OFF','OPEN','CLOSED') AND confirmed_state IS NOT NULL AND error_code IS NULL) OR (outcome='FAILED' AND confirmed_state IS NULL AND error_code IS NOT NULL AND error_code='DEVICE_FAILURE'))) OR (kind='NEVER_FORWARDED' AND outcome='NEVER_FORWARDED' AND source_revision IS NULL AND confirmed_state IS NULL AND applied_at IS NULL AND original_received_at IS NULL AND error_code IS NOT NULL AND error_code IN ('COMMAND_EXPIRED','PRIORITY_BLOCKED','STORAGE_FULL','CLOCK_UNTRUSTED'))",
            name="evidence_shape",
        ),
    )

    evidence_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    cmd_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT")
    )
    gateway_id: Mapped[str] = mapped_column(identifier_type(64))
    device_id: Mapped[str] = mapped_column(identifier_type())
    device_sequence: Mapped[int] = mapped_column(BigInteger)
    ledger_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(16))
    canonical_original: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    source_revision: Mapped[int | None] = mapped_column(BigInteger)
    original_connection_id: Mapped[str] = mapped_column(String(128))
    original_received_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    clock_quality: Mapped[str] = mapped_column(String(16))
    first_be_received_at: Mapped[datetime] = mapped_column(UTCDateTime)
    forwarding_connection_id: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(16))
    confirmed_state: Mapped[str | None] = mapped_column(String(8))
    error_code: Mapped[str | None] = mapped_column(String(32))
    durably_stored_at: Mapped[datetime] = mapped_column(UTCDateTime)
    backend_committed_at: Mapped[datetime] = mapped_column(UTCDateTime)


class CommandReconciliation(Base):
    """Bounded evidence-query state for a command with an uncertain result."""
    __tablename__ = "command_reconciliations"
    __table_args__ = (
        uuid_check("query_id"),
        uuid_check("query_process_id"),
        enum_check("last_outcome", ("EVIDENCE", "UNRESOLVED", "NOT_SEEN", "TIMEOUT")),
    )

    cmd_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("commands.cmd_id", ondelete="RESTRICT"),
        primary_key=True
    )
    query_id: Mapped[str | None] = mapped_column(String(36))
    query_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    query_deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    next_query_not_before: Mapped[datetime | None] = mapped_column(UTCDateTime)
    query_process_id: Mapped[str | None] = mapped_column(String(36))
    query_connection_id: Mapped[str | None] = mapped_column(String(128))
    last_outcome: Mapped[str | None] = mapped_column(String(16))


class CommandDiagnostic(Base):
    """Redacted evidence rejection metadata and content hash for investigation."""
    __tablename__ = "command_diagnostics"
    __table_args__ = (
        uuid_check("diagnostic_id"),
        enum_check(
            "reason",
            (
                "INVALID_EVIDENCE",
                "EVIDENCE_CONFLICT",
                "REVISION_CONFLICT",
                "LEDGER_MISMATCH",
                "CLOCK_ANOMALY",
                "STALE_SESSION",
                "INVALID_ALERT",
                "DATA_INTEGRITY_ERROR",
            ),
        ),
    )

    diagnostic_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)
    reason: Mapped[str] = mapped_column(String(32))
    cmd_id: Mapped[str | None] = mapped_column(String(36))
    gateway_id: Mapped[str | None] = mapped_column(identifier_type(64))
    device_id: Mapped[str | None] = mapped_column(identifier_type())
    evidence_id: Mapped[str | None] = mapped_column(String(36))
    canonical_sha256: Mapped[str | None] = mapped_column(String(64))


class LedAlertObservation(Base):
    """Independent ordered LED overlay evidence with a finite validity window."""
    __tablename__ = "led_alert_observations"
    __table_args__ = (
        device_fk(),
        uuid_check("ledger_id"),
        uuid_check("sync_id"),
        uuid_check("process_id"),
        counter_check("source_revision", 1),
        counter_check("report_sequence", 1),
        enum_check("state", ("ACTIVE", "INACTIVE", "UNKNOWN")),
        enum_check("clock_status", ("TRUSTED", "UNTRUSTED")),
        CheckConstraint(
            "(state IN ('INACTIVE','UNKNOWN') AND reasons='[]') OR (state='ACTIVE' AND reasons IN ('[\"DISCONNECT\"]','[\"SECURITY\"]','[\"DISCONNECT\",\"SECURITY\"]'))",
            name="state_reasons",
        ),
        CheckConstraint(
            "length(semantic_sha256)=64 AND replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(semantic_sha256,'0',''),'1',''),'2',''),'3',''),'4',''),'5',''),'6',''),'7',''),'8',''),'9',''),'a',''),'b',''),'c',''),'d',''),'e',''),'f','')=''",
            name="semantic_digest",
        ),
    )

    device_id: Mapped[str] = mapped_column(identifier_type(), primary_key=True)
    gateway_id: Mapped[str] = mapped_column(identifier_type(64))
    ledger_id: Mapped[str] = mapped_column(String(36))
    source_revision: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(8))
    reasons: Mapped[str] = mapped_column(Text)
    sync_id: Mapped[str] = mapped_column(String(36))
    forwarding_connection_id: Mapped[str] = mapped_column(String(128))
    process_id: Mapped[str] = mapped_column(String(36))
    report_sequence: Mapped[int] = mapped_column(BigInteger)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime] = mapped_column(UTCDateTime)
    clock_status: Mapped[str] = mapped_column(String(16))
    semantic_sha256: Mapped[str] = mapped_column(String(64))


Index(
    "uq_commands_unresolved_device",
    Command.device_id,
    unique=True,
    sqlite_where=text("executed_status IN ('PENDING','UNKNOWN')"),
    postgresql_where=text("executed_status IN ('PENDING','UNKNOWN')"),
)
Index("ix_commands_history", Command.created_at.desc(), Command.cmd_id.desc())
Index(
    "ix_commands_device_history",
    Command.device_id,
    Command.created_at.desc(),
    Command.cmd_id.desc(),
)
Index(
    "ix_commands_status_history",
    Command.executed_status,
    Command.created_at.desc(),
    Command.cmd_id.desc(),
)
Index("ix_commands_owner", Command.user_id, Command.cmd_id)
Index(
    "ix_commands_ack_deadline",
    Command.ack_deadline_at,
    sqlite_where=text("executed_status='PENDING' AND dispatch_started_at IS NOT NULL"),
    postgresql_where=text(
        "executed_status='PENDING' AND dispatch_started_at IS NOT NULL"
    ),
)
Index("ix_command_evidence_command", CommandEvidence.cmd_id)
Index("ix_command_evidence_received", CommandEvidence.first_be_received_at)

COMMAND_MODELS = (
    Command,
    DeviceControl,
    CommandDispatch,
    CommandEvidence,
    CommandReconciliation,
    CommandDiagnostic,
    LedAlertObservation,
)
