"""Closed human command input and public outcome projection."""

import json
import re
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from michan_backend.common.errors import Problem
from michan_backend.dashboard.canonical import identifier, timestamp
from michan_backend.dashboard.responses import stamp
from michan_backend.dashboard.schemas import (
    ID_PATTERN,
    TIMESTAMP_PATTERN,
    EntityId,
    GatewayId,
    QueryPairs,
    WireTimestamp,
    singleton_query,
)

from .models import Command

UUID_PATTERN = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
INTENTS = {
    ("FAN", "ON"): "TURN_ON_FAN",
    ("FAN", "OFF"): "TURN_OFF_FAN",
    ("LED", "ON"): "TURN_ON_LIGHT",
    ("LED", "OFF"): "TURN_OFF_LIGHT",
    ("SERVO", "OPEN"): "OPEN_DOOR",
    ("SERVO", "CLOSED"): "CLOSE_DOOR",
}


def canonical_uuid(value: object) -> str:
    """Require UUID-shaped text and return its canonical lowercase spelling."""
    if not isinstance(value, str) or re.fullmatch(UUID_PATTERN, value) is None:
        raise ValueError("Invalid UUID")

    return str(UUID(value))


def canonical(value: Any) -> str:
    """Serialize stable JSON content for idempotency and evidence comparisons."""
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        allow_nan=False
    )


class CreateCommandRequest(BaseModel):
    """Strict idempotent manual-control request for one provisioned device."""
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        hide_input_in_errors=True,
        regex_engine="python-re"
    )

    client_request_id: str = Field(
        pattern="^" + UUID_PATTERN + "$",
        json_schema_extra={"format": "uuid"}
    )
    device_id: EntityId
    requested_state: Literal["ON", "OFF", "OPEN", "CLOSED"]

    @field_validator("client_request_id")
    @classmethod
    def request_id(cls, value: str) -> str:
        """Normalize the client request UUID before idempotency lookup."""
        return canonical_uuid(value)

    @field_validator("device_id")
    @classmethod
    def device(cls, value: str) -> str:
        """Validate the device identifier without changing its spelling."""
        return identifier(value, 128)


PUBLIC_FIELDS = [
    "cmd_id",
    "client_request_id",
    "user_id",
    "gateway_id",
    "device_id",
    "device_sequence",
    "intent",
    "requested_state",
    "executed_status",
    "result_version",
    "error_code",
    "command_source",
    "recognition_source",
    "confidence_score",
    "raw_text",
    "suggestion_id",
    "created_at",
    "accepted_at",
    "dispatch_started_at",
    "sent_at",
    "ack_deadline_at",
    "ack_received_at",
    "unknown_since",
    "completed_at",
    "override_at_accept",
]


def project(command: Command, now: datetime) -> dict[str, Any]:
    """Build a public command view, projecting overdue ACKs as UNKNOWN immediately."""
    result = {name: getattr(command, name) for name in PUBLIC_FIELDS}
    # Projection does not wait for a queued timeout write behind the mutation guard.
    if (
        command.executed_status == "PENDING"
        and command.ack_deadline_at is not None
        and now >= command.ack_deadline_at
    ):
        result.update(
            executed_status="UNKNOWN",
            result_version=2,
            error_code="ACK_TIMEOUT",
            unknown_since=command.unknown_since or command.ack_deadline_at,
        )

    result["status_as_of"] = now

    return {
        key: stamp(value) if isinstance(value, datetime) else value
        for key, value in result.items()
    }


def history_query(pairs: QueryPairs, now: datetime, *, body: bytes = b"") -> dict[str, Any]:
    """Parse unique bounded history filters using the current effective command time."""
    values = singleton_query(
        pairs,
        {"from", "to", "device_id", "status", "limit", "offset"},
        body=body
    )
    field = "query"
    try:
        if ("from" in values) != ("to" in values):
            raise Problem(
                "VALIDATION_ERROR",
                errors=[
                    {"field": "to" if "from" in values else "from", "code": "required"}
                ],
            )

        field = "from"
        start = (
            timestamp(values["from"]) if "from" in values else now - timedelta(days=1)
        )
        field = "to"
        end = timestamp(values["to"]) if "to" in values else now
        if not start < end or end - start > timedelta(days=7):
            raise ValueError()

        result = {"from": start, "to": end, "device_id": None, "status": None}
        for field, default, minimum, maximum in (
            ("limit", "20", 1, 100),
            ("offset", "0", 0, 9223372036854775807),
        ):
            raw = values.get(field, default)
            digits = raw.lstrip("0") or "0"
            if (
                not re.fullmatch(r"[0-9]+", raw)
                or len(digits) > 19
                or not minimum <= int(digits) <= maximum
            ):
                raise ValueError()

            result[field] = int(digits)

        field = "device_id"
        if field in values:
            result[field] = identifier(values[field], 128)

        field = "status"
        if field in values:
            if values[field] not in {
                "PENDING",
                "SUCCEEDED",
                "FAILED",
                "REJECTED",
                "UNKNOWN",
            }:
                raise ValueError()

            result[field] = values[field]

        return result
    except ValueError, TypeError, OverflowError:
        raise Problem(
            "VALIDATION_ERROR",
            errors=[{"field": field, "code": "invalid_value"}]
        ) from None


CanonicalUUID = Annotated[
    str,
    Field(
        pattern="^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        json_schema_extra={"format": "uuid"},
    ),
]
Counter = Annotated[int, Field(ge=0, le=9223372036854775807)]
TIME_SCHEMA = {"type": "string", "format": "date-time", "pattern": TIMESTAMP_PATTERN}


class CommandDTO(BaseModel):
    """Public command outcome including provenance, versions and lifecycle timestamps."""
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        regex_engine="python-re",
        json_schema_extra={
            "allOf": [
                {
                    "if": {"properties": {"executed_status": {"const": "UNKNOWN"}}},
                    "then": {
                        "properties": {
                            "result_version": {"const": 2},
                            "unknown_since": TIME_SCHEMA,
                            "completed_at": {"type": "null"},
                            "accepted_at": TIME_SCHEMA,
                            "dispatch_started_at": TIME_SCHEMA,
                        }
                    },
                },
                {
                    "if": {"properties": {"executed_status": {"const": "PENDING"}}},
                    "then": {
                        "properties": {
                            "result_version": {"const": 1},
                            "completed_at": {"type": "null"},
                            "accepted_at": TIME_SCHEMA,
                        }
                    },
                },
                {
                    "if": {
                        "properties": {
                            "executed_status": {"enum": ["SUCCEEDED", "FAILED"]}
                        }
                    },
                    "then": {
                        "properties": {
                            "result_version": {"const": 3},
                            "completed_at": TIME_SCHEMA,
                            "accepted_at": TIME_SCHEMA,
                            "ack_received_at": TIME_SCHEMA,
                        }
                    },
                },
            ]
        },
    )

    cmd_id: CanonicalUUID
    client_request_id: CanonicalUUID | None
    user_id: CanonicalUUID | None
    gateway_id: GatewayId
    device_id: EntityId
    device_sequence: Annotated[int, Field(ge=1, le=9223372036854775807)] | None
    intent: Literal[
        "TURN_ON_FAN",
        "TURN_OFF_FAN",
        "TURN_ON_LIGHT",
        "TURN_OFF_LIGHT",
        "OPEN_DOOR",
        "CLOSE_DOOR",
    ]
    requested_state: Literal["ON", "OFF", "OPEN", "CLOSED"]
    executed_status: Literal["PENDING", "SUCCEEDED", "FAILED", "REJECTED", "UNKNOWN"]
    result_version: Literal[1, 2, 3]
    error_code: (
        Literal[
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
        ]
        | None
    )
    command_source: Literal[
        "VOICE",
        "UI_BUTTON",
        "HW_BUTTON",
        "SUGGESTION_CONFIRM",
        "TEMP_RULE",
        "RECOMMENDER",
        "SECURITY",
        "OFFLINE_RULE",
    ]
    recognition_source: Literal["AI", "RULE_FALLBACK", "CONTEXT", "NONE"]
    confidence_score: Annotated[float, Field(ge=0, le=1)] | None
    raw_text: Annotated[str, Field(max_length=4096)] | None
    suggestion_id: CanonicalUUID | None
    created_at: WireTimestamp
    status_as_of: WireTimestamp
    accepted_at: WireTimestamp | None
    dispatch_started_at: WireTimestamp | None
    sent_at: WireTimestamp | None
    ack_deadline_at: WireTimestamp | None
    ack_received_at: WireTimestamp | None
    unknown_since: WireTimestamp | None
    completed_at: WireTimestamp | None
    override_at_accept: WireTimestamp | None


class CommandList(BaseModel):
    """Paginated command history with its effective status evaluation time."""
    model_config = ConfigDict(extra="forbid", strict=True)

    items: list[CommandDTO] = Field(max_length=100)
    limit: int = Field(ge=1, le=100)
    offset: Counter
    total: Counter


def command_problem_schema() -> dict[str, Any]:
    """Describe command conflicts that may expose a nullable command identifier."""
    from michan_backend.common.errors import problem_responses

    schema = problem_responses(409)[409]["content"]["application/problem+json"][
        "schema"
    ]
    uuid = {
        "type": "string",
        "format": "uuid",
        "pattern": "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    }
    schema["properties"]["status"] = {"type": "integer", "const": 409}
    schema["properties"]["code"] = {
        "type": "string",
        "enum": [
            "REQUEST_ID_CONFLICT",
            "GATEWAY_OFFLINE",
            "GATEWAY_UNAVAILABLE",
            "DEVICE_BUSY",
            "DEVICE_RESULT_UNRESOLVED",
            "PRIORITY_BLOCKED",
            "COMMAND_NOT_DISPATCHED",
            "COMMAND_EXPIRED",
            "STORAGE_FULL",
            "CLOCK_UNTRUSTED",
        ],
    }
    schema["properties"]["cmd_id"] = {"anyOf": [uuid, {"type": "null"}]}
    schema["required"].append("cmd_id")
    schema["allOf"] = [
        {
            "if": {"properties": {"code": {"const": "REQUEST_ID_CONFLICT"}}},
            "then": {"properties": {"cmd_id": {"type": "null"}}},
            "else": {"properties": {"cmd_id": uuid}},
        }
    ]

    return schema


def history_parameters() -> list[dict[str, Any]]:
    """Describe command-history filters and exact integer limits for OpenAPI."""
    schemas = {
        "from": TIME_SCHEMA,
        "to": TIME_SCHEMA,
        "device_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "pattern": ID_PATTERN,
        },
        "status": {
            "type": "string",
            "enum": ["PENDING", "SUCCEEDED", "FAILED", "REJECTED", "UNKNOWN"],
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        "offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9223372036854775807,
            "default": 0,
        },
    }
    return [
        {"name": name, "in": "query", "required": False, "schema": schema}
        for name, schema in schemas.items()
    ]
