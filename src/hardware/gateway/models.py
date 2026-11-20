"""Strict models and validators for ``michan.gateway.v3`` messages.

Rules enforced here (mirrors docs/BACKEND_HW_INTEGRATION.md):

* one JSON object per message, no batch;
* no unknown fields, no duplicate keys, no NaN/Infinity;
* ``schema_version`` is the integer token ``3`` (never ``3.0``/``"3"``/true);
* canonical lowercase UUIDs for command/evidence/sync/ledger/connection IDs;
* RFC3339 timestamps with timezone and at most six fractional digits;
* counters are signed int64 integers (booleans rejected).
"""

import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

SCHEMA_VERSION = 3
MAX_MESSAGE_BYTES = 16384
INT64_MAX = 9223372036854775807

ALLOWED_INBOUND = {
    "connection.ready",
    "heartbeat.request",
    "telemetry.result",
    "settings.snapshot",
    "control.sync",
    "command.execute",
    "command.receipt",
    "command.query",
    "alarm.desired",
    "protocol.error",
}

INBOUND_FIELDS = {
    "connection.ready": {
        "type",
        "schema_version",
        "gateway_id",
        "server_time",
        "connection_id",
        "capabilities",
    },
    "heartbeat.request": {"type", "schema_version", "gateway_id", "heartbeat_id"},
    "telemetry.result": {
        "type",
        "schema_version",
        "gateway_id",
        "event_id",
        "disposition",
        "event",
        "issues",
        "attempt_id",
        "received_at",
        "retry_after_seconds",
    },
    "settings.snapshot": {
        "type",
        "schema_version",
        "gateway_id",
        "config_version",
        "settings",
    },
    "control.sync": {
        "type",
        "schema_version",
        "gateway_id",
        "sync_id",
        "device_id",
        "control_version",
        "manual_override_until",
        "source_revision_floor",
        "expected_ledger_id",
    },
    "command.execute": {
        "type",
        "schema_version",
        "gateway_id",
        "cmd_id",
        "device_id",
        "device_sequence",
        "intent",
        "requested_state",
        "accepted_at",
        "dispatch_started_at",
        "execute_before",
        "manual_override_until",
        "original_connection_id",
        "command_source",
    },
    "command.receipt": {
        "type",
        "schema_version",
        "gateway_id",
        "cmd_id",
        "evidence_id",
        "disposition",
        "result_version",
    },
    "command.query": {
        "type",
        "schema_version",
        "gateway_id",
        "query_id",
        "cmd_id",
        "device_id",
        "device_sequence",
    },
    "alarm.desired": {
        "type",
        "schema_version",
        "gateway_id",
        "version",
        "security",
        "sound_requested",
    },
    "protocol.error": {"type", "schema_version", "code", "retry_after_seconds"},
}

INBOUND_REQUIRED = {
    "connection.ready": {
        "type",
        "schema_version",
        "gateway_id",
        "server_time",
        "connection_id",
        "capabilities",
    },
    "heartbeat.request": {"type", "schema_version", "gateway_id", "heartbeat_id"},
    "telemetry.result": {
        "type",
        "schema_version",
        "gateway_id",
        "event_id",
        "disposition",
    },
    "settings.snapshot": {
        "type",
        "schema_version",
        "gateway_id",
        "config_version",
        "settings",
    },
    "control.sync": {
        "type",
        "schema_version",
        "gateway_id",
        "sync_id",
        "device_id",
        "control_version",
        "manual_override_until",
        "source_revision_floor",
        "expected_ledger_id",
    },
    "command.execute": {
        "type",
        "schema_version",
        "gateway_id",
        "cmd_id",
        "device_id",
        "device_sequence",
        "intent",
        "requested_state",
        "accepted_at",
        "dispatch_started_at",
        "execute_before",
        "manual_override_until",
        "original_connection_id",
        "command_source",
    },
    "command.receipt": {
        "type",
        "schema_version",
        "gateway_id",
        "cmd_id",
        "evidence_id",
        "disposition",
        "result_version",
    },
    "command.query": {
        "type",
        "schema_version",
        "gateway_id",
        "query_id",
        "cmd_id",
        "device_id",
        "device_sequence",
    },
    "alarm.desired": {
        "type",
        "schema_version",
        "gateway_id",
        "version",
        "security",
        "sound_requested",
    },
    "protocol.error": {"type", "schema_version", "code"},
}

TELEMETRY_DISPOSITIONS = {
    "ACCEPTED",
    "DUPLICATE",
    "EVENT_ID_CONFLICT",
    "INVALID_ENVELOPE",
    "INVALID_TIMESTAMP",
    "UNKNOWN_ID",
    "RELATION_MISMATCH",
    "RATE_LIMITED",
    "BACKPRESSURE",
    "STORAGE_UNAVAILABLE",
    "SETUP_REQUIRED",
    "CONFIGURATION_ERROR",
    "DATA_INTEGRITY_ERROR",
    "QUARANTINED",
    "VALIDATION_FAILED",
}

COMMAND_SOURCES = {
    "UI_BUTTON",
    "VOICE",
    "SUGGESTION_CONFIRM",
    "TEMP_RULE",
    "RECOMMENDER",
}

COMMAND_DISPOSITIONS = {"ACCEPTED", "DUPLICATE", "CONFLICT"}
CLOCK_STATUSES = {"TRUSTED", "UNTRUSTED"}
LOOKUP_STATUSES = {"EVIDENCE", "UNRESOLVED", "NOT_SEEN"}

UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)
HEARTBEAT_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class ProtocolError(ValueError):
    """A safe protocol error that can be reported as ``protocol.error``."""

    def __init__(self, code, message="", close_code=None):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.close_code = close_code


class CommandConflict(ProtocolError):
    def __init__(self, message="COMMAND_ID_CONFLICT"):
        super().__init__("COMMAND_ID_CONFLICT", message, close_code=1008)


class LedgerMismatch(Exception):
    """Raised when ``expected_ledger_id`` does not match the durable ledger."""


# ---------------------------------------------------------------------------
# Timestamps
# ---------------------------------------------------------------------------
def utc_now():
    return datetime.now(timezone.utc)


def format_timestamp(value):
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def now_rfc3339():
    return format_timestamp(utc_now())


def parse_timestamp(value):
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        raise ProtocolError("INVALID_TIMESTAMP", "invalid RFC3339 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProtocolError("INVALID_TIMESTAMP", "invalid RFC3339 timestamp") from exc
    if parsed.tzinfo is None:
        raise ProtocolError("INVALID_TIMESTAMP", "timestamp must carry a timezone")
    return parsed.astimezone(timezone.utc)


def timestamp_plus(seconds):
    return format_timestamp(utc_now() + timedelta(seconds=seconds))


def strict_ts_now_after(previous):
    """Return a fresh timestamp that is strictly greater than ``previous``."""
    current = utc_now()
    if previous:
        try:
            prior = parse_timestamp(previous)
        except ProtocolError:
            prior = None
        if prior is not None and current <= prior:
            current = prior + timedelta(microseconds=1)
    return format_timestamp(current)


# ---------------------------------------------------------------------------
# Primitive validators
# ---------------------------------------------------------------------------
def _reject_constant(token):
    raise ProtocolError(
        "INVALID_JSON", "NaN/Infinity is not valid JSON: %s" % token, 1007
    )


def _strict_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ProtocolError("INVALID_JSON", "non-finite JSON number", 1007)
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(
                "INVALID_JSON", "duplicate JSON key: %s" % key, 1007
            )
        result[key] = value
    return result


def decode_message(text):
    """Parse one JSON text frame strictly; reject duplicate keys/NaN/Infinity."""
    if isinstance(text, (bytes, bytearray)):
        if len(text) > MAX_MESSAGE_BYTES:
            raise ProtocolError("INVALID_ENVELOPE", "message exceeds 16384 bytes", 1009)
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("INVALID_JSON", "invalid UTF-8", 1007) from exc
    if not isinstance(text, str):
        raise ProtocolError("INVALID_JSON", "expected a JSON text object")
    if len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise ProtocolError("INVALID_ENVELOPE", "message exceeds 16384 bytes", 1009)
    try:
        value = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_strict_float,
            object_pairs_hook=_unique_object,
        )
    except ProtocolError:
        raise
    except (ValueError, TypeError) as exc:
        raise ProtocolError("INVALID_JSON", "malformed JSON", 1007) from exc
    if not isinstance(value, dict):
        raise ProtocolError("INVALID_ENVELOPE", "message must be a JSON object")
    return value


def require_int(value, name, minimum=None, maximum=None):
    if type(value) is not int:
        raise ProtocolError("INVALID_ENVELOPE", "%s must be an integer" % name)
    if minimum is not None and value < minimum:
        raise ProtocolError("INVALID_ENVELOPE", "%s below minimum" % name)
    if maximum is not None and value > maximum:
        raise ProtocolError("INVALID_ENVELOPE", "%s above maximum" % name)
    return value


def require_bool(value, name):
    if type(value) is not bool:
        raise ProtocolError("INVALID_ENVELOPE", "%s must be a boolean" % name)
    return value


def require_number(value, name):
    if type(value) not in (int, float) or isinstance(value, bool):
        raise ProtocolError("INVALID_ENVELOPE", "%s must be a JSON number" % name)
    if not math.isfinite(float(value)):
        raise ProtocolError("INVALID_ENVELOPE", "%s must be finite" % name)
    return value


def require_str(value, name, allow_empty=False):
    if not isinstance(value, str):
        raise ProtocolError("INVALID_ENVELOPE", "%s must be a string" % name)
    if not allow_empty and not value:
        raise ProtocolError("INVALID_ENVELOPE", "%s must not be empty" % name)
    return value


def require_id(value, name, max_length=128):
    value = require_str(value, name)
    if len(value) > max_length:
        raise ProtocolError("INVALID_ENVELOPE", "%s is too long" % name)
    if value != value.strip() or CONTROL_CHARS_RE.search(value):
        raise ProtocolError("INVALID_ENVELOPE", "%s has invalid characters" % name)
    return value


def require_uuid(value, name):
    value = require_str(value, name)
    if not UUID_RE.match(value):
        raise ProtocolError("INVALID_ENVELOPE", "%s must be a canonical UUID" % name)
    return value


def require_timestamp(value, name):
    parse_timestamp(value)
    return value


def require_nullable(value, validator, name):
    if value is None:
        return None
    return validator(value, name)


def new_uuid():
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------
def validate_envelope(frame, expected_gateway_id=None):
    if not isinstance(frame, dict):
        raise ProtocolError("INVALID_ENVELOPE", "frame must be an object")
    frame_type = frame.get("type")
    if frame_type not in ALLOWED_INBOUND:
        raise ProtocolError("UNSUPPORTED_TYPE", "unsupported type")

    allowed = INBOUND_FIELDS[frame_type]
    unknown = set(frame) - allowed
    if unknown:
        raise ProtocolError(
            "INVALID_ENVELOPE",
            "unknown field(s): %s" % ",".join(sorted(unknown)),
        )
    missing = INBOUND_REQUIRED[frame_type] - set(frame)
    if missing:
        raise ProtocolError(
            "INVALID_ENVELOPE",
            "missing field(s): %s" % ",".join(sorted(missing)),
        )

    if type(frame.get("schema_version")) is not int or frame["schema_version"] != 3:
        raise ProtocolError("UNSUPPORTED_VERSION", "schema_version must be integer 3")

    if frame_type != "protocol.error":
        gateway_id = require_id(frame.get("gateway_id"), "gateway_id", 64)
        if expected_gateway_id is not None and gateway_id != expected_gateway_id:
            raise ProtocolError("GATEWAY_MISMATCH", "gateway_id does not match")

    validator = _TYPE_VALIDATORS.get(frame_type)
    if validator is not None:
        validator(frame)
    return frame


def _validate_connection_ready(frame):
    require_timestamp(frame["server_time"], "server_time")
    require_uuid(frame["connection_id"], "connection_id")
    if not isinstance(frame["capabilities"], list):
        raise ProtocolError("INVALID_ENVELOPE", "capabilities must be a list")
    for item in frame["capabilities"]:
        require_str(item, "capability")


def _validate_heartbeat_request(frame):
    if not isinstance(frame["heartbeat_id"], str) or not HEARTBEAT_ID_RE.match(
        frame["heartbeat_id"]
    ):
        raise ProtocolError("HEARTBEAT_INVALID", "heartbeat_id must be 32 hex chars")


def _validate_settings_snapshot(frame):
    require_int(frame["config_version"], "config_version", 1, INT64_MAX)
    validate_settings(frame["settings"])


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ProtocolError("SETTINGS_INVALID", "settings must be an object")
    if set(settings) != {"automation_mode", "temperature_threshold"}:
        raise ProtocolError(
            "SETTINGS_INVALID",
            "settings must contain exactly automation_mode and temperature_threshold",
        )
    if settings["automation_mode"] not in ("Suggest", "Auto"):
        raise ProtocolError("SETTINGS_INVALID", "automation_mode must be Suggest/Auto")
    threshold = require_number(
        settings["temperature_threshold"], "temperature_threshold"
    )
    if threshold < 0 or threshold > 50:
        raise ProtocolError("SETTINGS_INVALID", "temperature_threshold out of range")
    if abs(round(float(threshold) * 10) - float(threshold) * 10) > 1e-9:
        raise ProtocolError("SETTINGS_INVALID", "temperature_threshold step must be 0.1")
    return settings


def _validate_control_sync(frame):
    require_uuid(frame["sync_id"], "sync_id")
    require_id(frame["device_id"], "device_id")
    require_int(frame["control_version"], "control_version", 0, INT64_MAX)
    require_nullable(
        frame["manual_override_until"], require_timestamp, "manual_override_until"
    )
    require_int(frame["source_revision_floor"], "source_revision_floor", 0, INT64_MAX)
    require_nullable(frame["expected_ledger_id"], require_uuid, "expected_ledger_id")


def _validate_command_execute(frame):
    require_uuid(frame["cmd_id"], "cmd_id")
    require_id(frame["device_id"], "device_id")
    require_int(frame["device_sequence"], "device_sequence", 0, INT64_MAX)
    require_str(frame["intent"], "intent")
    require_str(frame["requested_state"], "requested_state")
    require_timestamp(frame["accepted_at"], "accepted_at")
    require_timestamp(frame["dispatch_started_at"], "dispatch_started_at")
    require_timestamp(frame["execute_before"], "execute_before")
    require_nullable(
        frame["manual_override_until"], require_timestamp, "manual_override_until"
    )
    require_uuid(frame["original_connection_id"], "original_connection_id")
    if frame["command_source"] not in COMMAND_SOURCES:
        raise ProtocolError("INVALID_ENVELOPE", "unsupported command_source")


def _validate_command_receipt(frame):
    require_uuid(frame["cmd_id"], "cmd_id")
    require_uuid(frame["evidence_id"], "evidence_id")
    if frame["disposition"] not in COMMAND_DISPOSITIONS:
        raise ProtocolError("INVALID_ENVELOPE", "invalid receipt disposition")
    require_int(frame["result_version"], "result_version", 0, INT64_MAX)


def _validate_command_query(frame):
    require_uuid(frame["query_id"], "query_id")
    require_uuid(frame["cmd_id"], "cmd_id")
    require_id(frame["device_id"], "device_id")
    require_int(frame["device_sequence"], "device_sequence", 0, INT64_MAX)


def _validate_alarm_desired(frame):
    require_int(frame["version"], "version", 1, INT64_MAX)
    require_bool(frame["security"], "security")
    require_bool(frame["sound_requested"], "sound_requested")


def _validate_telemetry_result(frame):
    require_id(frame["event_id"], "event_id")
    disposition = frame["disposition"]
    if disposition not in TELEMETRY_DISPOSITIONS:
        raise ProtocolError("INVALID_ENVELOPE", "invalid telemetry disposition")
    if "retry_after_seconds" in frame and frame["retry_after_seconds"] is not None:
        require_number(frame["retry_after_seconds"], "retry_after_seconds")
    if "received_at" in frame and frame["received_at"] is not None:
        require_timestamp(frame["received_at"], "received_at")
    if "issues" in frame and frame["issues"] is not None:
        if not isinstance(frame["issues"], list):
            raise ProtocolError("INVALID_ENVELOPE", "issues must be a list")
    if "event" in frame and frame["event"] is not None:
        if not isinstance(frame["event"], dict):
            raise ProtocolError("INVALID_ENVELOPE", "event must be an object")


def _validate_protocol_error(frame):
    require_str(frame["code"], "code")
    if "retry_after_seconds" in frame and frame["retry_after_seconds"] is not None:
        require_number(frame["retry_after_seconds"], "retry_after_seconds")


_TYPE_VALIDATORS = {
    "connection.ready": _validate_connection_ready,
    "heartbeat.request": _validate_heartbeat_request,
    "telemetry.result": _validate_telemetry_result,
    "settings.snapshot": _validate_settings_snapshot,
    "control.sync": _validate_control_sync,
    "command.execute": _validate_command_execute,
    "command.receipt": _validate_command_receipt,
    "command.query": _validate_command_query,
    "alarm.desired": _validate_alarm_desired,
    "protocol.error": _validate_protocol_error,
}


# ---------------------------------------------------------------------------
# Outbound builders
# ---------------------------------------------------------------------------
def build_frame(frame_type, gateway_id, **fields):
    frame = {"type": frame_type, "schema_version": SCHEMA_VERSION, "gateway_id": gateway_id}
    frame.update(fields)
    return frame


def build_protocol_error(code, retry_after_seconds=None):
    frame = {
        "type": "protocol.error",
        "schema_version": SCHEMA_VERSION,
        "code": code,
    }
    if retry_after_seconds is not None:
        frame["retry_after_seconds"] = retry_after_seconds
    return frame


# ---------------------------------------------------------------------------
# Typed helpers
# ---------------------------------------------------------------------------
@dataclass
class Settings:
    automation_mode: str
    temperature_threshold: float

    @classmethod
    def from_dict(cls, value):
        validate_settings(value)
        return cls(
            automation_mode=value["automation_mode"],
            temperature_threshold=float(value["temperature_threshold"]),
        )

    def to_dict(self):
        return {
            "automation_mode": self.automation_mode,
            "temperature_threshold": self.temperature_threshold,
        }


@dataclass
class AlarmDesired:
    version: int
    security: bool
    sound_requested: bool


@dataclass
class CommandExecute:
    cmd_id: str
    device_id: str
    device_sequence: int
    intent: str
    requested_state: str
    accepted_at: str
    dispatch_started_at: str
    execute_before: str
    manual_override_until: str
    original_connection_id: str
    command_source: str

    @classmethod
    def from_frame(cls, frame):
        return cls(
            cmd_id=frame["cmd_id"],
            device_id=frame["device_id"],
            device_sequence=frame["device_sequence"],
            intent=frame["intent"],
            requested_state=frame["requested_state"],
            accepted_at=frame["accepted_at"],
            dispatch_started_at=frame["dispatch_started_at"],
            execute_before=frame["execute_before"],
            manual_override_until=frame["manual_override_until"],
            original_connection_id=frame["original_connection_id"],
            command_source=frame["command_source"],
        )

    def immutable_payload(self):
        return {
            "device_id": self.device_id,
            "device_sequence": self.device_sequence,
            "intent": self.intent,
            "requested_state": self.requested_state,
            "accepted_at": self.accepted_at,
            "dispatch_started_at": self.dispatch_started_at,
            "execute_before": self.execute_before,
            "manual_override_until": self.manual_override_until,
            "original_connection_id": self.original_connection_id,
            "command_source": self.command_source,
        }
