"""Closed v2 command input. Transport version tokens are checked before this parser."""

from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationInfo,
    field_validator,
    model_validator,
)

from michan_backend.dashboard.canonical import identifier, timestamp

from .models import MAX_COUNTER
from .schemas import canonical_uuid


class Wire(BaseModel):
    """Strict base for closed command messages with shared identifier/counter policy."""
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    @field_validator("*", mode="before")
    @classmethod
    def field_policy(cls, value: Any, info: ValidationInfo) -> Any:
        """Validate identifiers, counters and timestamps before field-specific parsing."""
        name = info.field_name
        if value is None:
            return value

        if (
            name
            in {
                "sync_id",
                "ledger_id",
                "cmd_id",
                "evidence_id",
                "query_id",
                "original_connection_id",
            }
            and canonical_uuid(value) != value
        ):
            raise ValueError("Noncanonical UUID")

        if name in {"device_id", "gateway_id"}:
            identifier(value, 64 if name == "gateway_id" else 128)

        if name in {
            "source_revision",
            "device_sequence",
            "report_sequence",
            "control_version",
            "source_revision_floor",
        }:
            minimum = 0 if name == "source_revision_floor" else 1
            if type(value) is not int or not minimum <= value <= MAX_COUNTER:
                raise ValueError("Invalid counter")

        if name.endswith("_at") or name == "stored_manual_override_until":
            timestamp(value)

        return value


class OriginalEvidence(Wire):
    """Gateway's durable original execution facts, independent of the forwarding session."""
    evidence_id: str
    cmd_id: str
    gateway_id: str
    device_id: str
    device_sequence: int
    ledger_id: str
    original_connection_id: str
    kind: Literal["MICROBIT_ACK", "NEVER_FORWARDED"]
    source_revision: int | None
    intent: Literal[
        "TURN_ON_FAN",
        "TURN_OFF_FAN",
        "TURN_ON_LIGHT",
        "TURN_OFF_LIGHT",
        "OPEN_DOOR",
        "CLOSE_DOOR",
    ]
    requested_state: Literal["ON", "OFF", "OPEN", "CLOSED"]
    outcome: Literal["APPLIED", "FAILED", "NEVER_FORWARDED"]
    confirmed_state: Literal["ON", "OFF", "OPEN", "CLOSED"] | None
    error_code: (
        Literal[
            "DEVICE_FAILURE",
            "COMMAND_EXPIRED",
            "PRIORITY_BLOCKED",
            "STORAGE_FULL",
            "CLOCK_UNTRUSTED",
        ] | None
    )
    applied_at: str | None
    gateway_ack_received_at: str | None
    clock_quality: Literal["TRUSTED", "UNTRUSTED", "ABSENT"]
    durably_stored_at: str
    stored_manual_override_until: str | None

    @model_validator(mode="after")
    def original_shape(self) -> Self:
        """Require outcome fields consistent with applied, failed or never-forwarded evidence."""
        if self.kind == "NEVER_FORWARDED":
            valid = (
                self.outcome == "NEVER_FORWARDED"
                and self.source_revision is None
                and self.confirmed_state is None
                and self.applied_at is None
                and self.gateway_ack_received_at is None
                and self.error_code
                in {
                    "COMMAND_EXPIRED",
                    "PRIORITY_BLOCKED",
                    "STORAGE_FULL",
                    "CLOCK_UNTRUSTED",
                }
            )
        else:
            valid = (
                self.source_revision is not None
                and self.gateway_ack_received_at is not None
                and (
                    (
                        self.outcome == "APPLIED"
                        and self.confirmed_state == self.requested_state
                        and self.error_code is None
                    )
                    or (
                        self.outcome == "FAILED"
                        and self.confirmed_state is None
                        and self.error_code == "DEVICE_FAILURE"
                    )
                )
            )

        if not valid:
            raise ValueError("Invalid evidence semantics")

        return self


class Envelope(Wire):
    """Common version and Gateway identity carried by command transport messages."""
    schema_version: Literal[2]
    gateway_id: str


class ControlApplied(Envelope):
    """Gateway receipt for a control handover and its durable ledger identity."""
    type: Literal["control.applied"]
    sync_id: str
    device_id: str
    control_version: int
    stored_manual_override_until: str | None
    source_revision_floor: int
    ledger_id: str
    clock_status: Literal["TRUSTED", "UNTRUSTED"]


class LedAlertState(Envelope):
    """Ordered LED overlay report bound to a control sync and source ledger."""
    type: Literal["led.alert.state"]
    device_id: str
    ledger_id: str
    sync_id: str
    report_sequence: int
    source_revision: int
    state: Literal["ACTIVE", "INACTIVE", "UNKNOWN"]
    reasons: list[Literal["DISCONNECT", "SECURITY"]]
    observed_at: str
    clock_status: Literal["TRUSTED", "UNTRUSTED"]

    @model_validator(mode="after")
    def reasons_match(self) -> Self:
        """Require unique sorted reasons exactly when the LED overlay is active."""
        if self.reasons != sorted(set(self.reasons)) or bool(self.reasons) != (
            self.state == "ACTIVE"
        ):
            raise ValueError("Invalid reasons")

        return self


class CommandEvidenceFrame(Envelope):
    """Transport envelope carrying one original command evidence record."""
    type: Literal["command.evidence"]
    evidence: OriginalEvidence


class CommandQueryResult(Envelope):
    """Evidence lookup response that preserves uncertainty when evidence is absent."""
    type: Literal["command.query_result"]
    query_id: str
    cmd_id: str
    device_id: str
    device_sequence: int
    lookup_status: Literal["EVIDENCE", "UNRESOLVED", "NOT_SEEN"]
    evidence: OriginalEvidence | None

    @model_validator(mode="after")
    def result_shape(self) -> Self:
        """Require evidence content if and only if lookup_status is EVIDENCE."""
        if (self.lookup_status == "EVIDENCE") != (self.evidence is not None):
            raise ValueError("Invalid query result")

        return self


INPUTS = {
    "control.applied": ControlApplied,
    "led.alert.state": LedAlertState,
    "command.evidence": CommandEvidenceFrame,
    "command.query_result": CommandQueryResult,
}
