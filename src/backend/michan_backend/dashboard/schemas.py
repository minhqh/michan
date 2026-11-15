"""Dashboard DTOs and strict post-admission query parsing."""

import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, NotRequired, Self, TypedDict

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, model_validator

from michan_backend.common.errors import Problem

from .canonical import identifier, timestamp

QueryPairs = Iterable[tuple[str, str]]
StorageRow = Mapping[str, Any]

# Python str.strip() whitespace outside Cc. Spell it out so ECMAScript
# schema consumers accept the same IDs, including embedded line separators.
_ID_SPACE = r"[\u0020\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]"
ID_PATTERN = (
    rf"^(?!{_ID_SPACE})(?![\s\S]*{_ID_SPACE}$)"
    r"[^\u0000-\u001F\u007F-\u009F\uD800-\uDFFF]+(?![\s\S])"
)
TIMESTAMP_PATTERN = (
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$"
)
GatewayId = Annotated[str, Field(min_length=1, max_length=64, pattern=ID_PATTERN)]
EntityId = Annotated[str, Field(min_length=1, max_length=128, pattern=ID_PATTERN)]
WireTimestamp = Annotated[
    str,
    Field(pattern=TIMESTAMP_PATTERN, json_schema_extra={"format": "date-time"})
]


class DashboardDTO(BaseModel):
    """Strict closed base for dashboard wire models."""
    model_config = ConfigDict(extra="forbid", strict=True, regex_engine="python-re")


class Connection(DashboardDTO):
    """Current-process liveness evidence and persistent trusted last-seen watermark."""
    status: Literal["ONLINE", "OFFLINE", "UNKNOWN"]
    observed_at: WireTimestamp | None
    last_seen: WireTimestamp | None


class Gateway(DashboardDTO):
    """Public provisioned Gateway identity with its connection projection."""
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    connection: Connection


class Device(DashboardDTO):
    """Provisioned actuator identity and explicit unknown initial state."""
    device_id: EntityId
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    type: Literal["FAN", "SERVO", "LED"]
    confirmed_state: Literal["ON", "OFF", "OPEN", "CLOSED", "UNKNOWN"]
    last_updated: WireTimestamp | None
    last_command_id: EntityId | None


class GatewaysResponse(DashboardDTO):
    """Closed collection of public Gateway projections."""
    items: list[Gateway]


class DevicesResponse(DashboardDTO):
    """Closed collection of provisioned actuator projections."""
    items: list[Device]


# Decimal values are emitted as unquoted JSON numbers by DashboardResponse.
WireNumber = Annotated[Decimal, WithJsonSchema({"type": "number"})]
Unit = Literal["Cel", "%", "raw", "state"]
QualityReason = Literal[
    "MISSING",
    "NULL_VALUE",
    "WRONG_TYPE",
    "NON_FINITE",
    "OUT_OF_RANGE",
    "NON_INTEGER"
]


class Source(DashboardDTO):
    """Measurement event provenance used by a current value or error."""
    event_id: EntityId
    measured_at: WireTimestamp
    received_at: WireTimestamp


class QuantityError(DashboardDTO):
    """Quality failure paired with the source event that caused it."""
    source: Source
    quality: Literal["MISSING", "INVALID"]
    reason: QualityReason


class LatestQuantity(DashboardDTO):
    """Current exact value, freshness and independently tracked measurement error."""
    value: WireNumber | None
    unit: Unit | None
    source: Source | None
    freshness: Literal["FRESH", "STALE", "NO_DATA", "UNKNOWN"]
    freshness_reason: Literal["FUTURE_CLOCK_ANOMALY"] | None
    quality: Literal["VALID", "MISSING", "INVALID", "UNKNOWN", "NOT_APPLICABLE"]
    error: QuantityError | None


class LatestQuantities(DashboardDTO):
    """Fixed set of quantity slots including explicit non-applicable values."""
    temperature: LatestQuantity
    humidity: LatestQuantity
    light: LatestQuantity
    door_open: LatestQuantity


class LatestSensor(DashboardDTO):
    """Provisioned sensor identity with its per-quantity current snapshot."""
    sensor_id: EntityId
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    type: Literal["DHT11", "LDR", "REED"]
    quantities: LatestQuantities


class LatestSensorsResponse(DashboardDTO):
    """Sensor snapshot evaluated at one timestamp and configured freshness threshold."""
    evaluated_at: WireTimestamp
    max_sensor_age_seconds: int = Field(ge=1, le=3600)
    items: list[LatestSensor]


class QuantityDomain(TypedDict):
    """Validated provisioned unit, numeric kind and bounds for one quantity."""
    quantity: str
    unit: str
    numeric_kind: Literal["number", "integer"]
    minimum: Decimal
    maximum: Decimal


class ClassifiedQuantity(TypedDict):
    """Internal exact value text or quality failure produced by classification."""
    quantity: str
    value_text: str | None
    quality: Literal["VALID", "MISSING", "INVALID"]
    reason: str | None


class DiagnosticIssue(TypedDict):
    """Safe contract field path and issue code retained in ingestion diagnostics."""
    path: str
    reason: str


class EventSummary(TypedDict):
    """Internal public event identity and quality summary for ingestion receipts."""
    gateway_id: str
    event_id: str
    sensor_id: str
    measured_at: datetime
    received_at: datetime
    is_replay: bool
    quality_summary: str


class IngestionResult(TypedDict):
    """Closed outcome metadata for a single admitted ingestion attempt."""
    disposition: str
    event: NotRequired[EventSummary]
    attempt_id: NotRequired[str]
    received_at: NotRequired[datetime]
    issues: NotRequired[list[DiagnosticIssue]]


class ItemsResponse(TypedDict):
    """Internal collection projection returned before HTTP DTO validation."""
    items: list[dict[str, Any]]


class LatestResponse(ItemsResponse):
    """Internal exact-number snapshot with shared evaluation metadata."""
    evaluated_at: str
    max_sensor_age_seconds: int


def singleton_query(
    pairs: QueryPairs,
    allowed: set[str],
    *,
    body: bytes = b""
) -> dict[str, str]:
    """Reject unknown/duplicate query keys and forbidden request bodies."""
    result = {}
    for key, value in pairs:
        if key not in allowed:
            raise Problem(
                "VALIDATION_ERROR",
                errors=[{"field": "query", "code": "unknown_field"}]
            )

        if key in result:
            raise Problem(
                "VALIDATION_ERROR",
                errors=[{"field": key, "code": "invalid_value"}]
            )

        result[key] = value

    if body:
        raise Problem(
            "VALIDATION_ERROR",
            errors=[{"field": "body", "code": "invalid_value"}]
        )

    return result


def sensor_filters(
    pairs: QueryPairs,
    *,
    body: bytes = b"",
    devices_only: bool = False
) -> dict[str, str]:
    """Parse optional unique Gateway/sensor identifiers for current sensor reads."""
    limits = (
        {"gateway_id": 64} if devices_only else {"gateway_id": 64, "sensor_id": 128}
    )
    result = singleton_query(pairs, set(limits), body=body)
    for key, value in result.items():
        try:
            identifier(value, limits[key])
        except ValueError:
            raise Problem(
                "VALIDATION_ERROR",
                errors=[{"field": key, "code": "invalid_value"}]
            ) from None

    return result
