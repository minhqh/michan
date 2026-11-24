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


class LedAlert(DashboardDTO):
    """Conservative LED safety overlay with provenance and bounded evidence validity."""
    model_config = ConfigDict(json_schema_extra={"allOf": [
        {"if": {"properties": {"state": {"const": "UNKNOWN"}}},
            "then": {"properties": {key: {"type": "null"} for key in
                ("source_revision", "observed_at", "valid_until")}}},
        {"if": {"properties": {"state": {"enum": ["ACTIVE", "INACTIVE"]}}},
            "then": {"properties": {
                "source_revision": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
                **{key: {"type": "string", "format": "date-time", "pattern": TIMESTAMP_PATTERN}
                    for key in ("observed_at", "valid_until")}}}},
        {
            "if": {"properties": {"state": {"const": "ACTIVE"}}},
            "then": {"properties": {"reasons": {"minItems": 1}}},
            "else": {"properties": {"reasons": {"maxItems": 0}}}
        },
    ]})

    state: Annotated[
        Literal["ACTIVE", "INACTIVE", "UNKNOWN"],
        WithJsonSchema({"enum": ["ACTIVE", "INACTIVE", "UNKNOWN"]})
    ]
    reasons: list[Annotated[
        Literal["DISCONNECT", "SECURITY"],
        WithJsonSchema({"enum": ["DISCONNECT", "SECURITY"]})
    ]] = Field(
        max_length=2,
        json_schema_extra={"uniqueItems": True}
    )
    source_revision: Annotated[int, Field(ge=1, le=9223372036854775807)] | None
    observed_at: WireTimestamp | None
    valid_until: WireTimestamp | None

    @model_validator(mode="after")
    def coherent_alert(self) -> Self:
        """Require evidence fields exactly when the LED overlay has a known state."""
        metadata = (self.source_revision, self.observed_at, self.valid_until)
        if (len(self.reasons) != len(set(self.reasons))
            or (self.state == "ACTIVE") != bool(self.reasons)
            or (self.state == "UNKNOWN" and any(value is not None for value in metadata))
            or (self.state != "UNKNOWN" and any(value is None for value in metadata))):
            raise ValueError("Inconsistent LED alert")

        return self


def device_schema(schema: dict[str, Any]) -> None:
    # Use the generated reference so standalone JSON Schema and OpenAPI both work.
    """Add device-kind constraints for the LED-only alert projection to OpenAPI."""
    alert_ref = next(item for item in schema["properties"]["led_alert"]["anyOf"] if "$ref" in item)
    schema["allOf"] = [{
        "if": {"properties": {"type": {"const": "LED"}}},
        "then": {"properties": {
            "led_alert": alert_ref,
            "confirmed_state": {"enum": ["ON", "OFF", "UNKNOWN"]}
        }},
        "else": {"properties": {"led_alert": {"type": "null"}}},
    }]


class Device(DashboardDTO):
    """Public actuator identity with confirmed state, override and evidence provenance."""
    model_config = ConfigDict(json_schema_extra=device_schema)

    device_id: EntityId
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    type: Literal["FAN", "SERVO", "LED"]
    confirmed_state: Literal["ON", "OFF", "OPEN", "CLOSED", "UNKNOWN"]
    last_updated: WireTimestamp | None
    last_command_id: EntityId | None
    manual_override_until: WireTimestamp | None
    last_updated_source: Literal["SOURCE_APPLIED", "BACKEND_RECEIVED", "LEGACY"] | None
    led_alert: LedAlert | None

    @model_validator(mode="after")
    def coherent_device(self) -> Self:
        """Validate device-kind-specific state and LED overlay consistency."""
        if ((self.type == "LED") != (self.led_alert is not None)
            or (self.type == "LED" and self.confirmed_state not in {"ON", "OFF", "UNKNOWN"})):
            raise ValueError("Inconsistent LED projection")

        return self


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


class HistoryQuantity(DashboardDTO):
    """Historical quantity value and quality classification from one immutable event."""
    value: WireNumber | None
    unit: Unit | None
    quality: Literal["VALID", "MISSING", "INVALID", "NOT_APPLICABLE"]
    reason: QualityReason | None


class HistoryQuantities(DashboardDTO):
    """Fixed quantity slots representing a historical sensor event."""
    temperature: HistoryQuantity
    humidity: HistoryQuantity
    light: HistoryQuantity
    door_open: HistoryQuantity


class SensorEvent(DashboardDTO):
    """Public historical event identity, timestamps and classified measurements."""
    gateway_id: GatewayId
    event_id: EntityId
    sensor_id: EntityId
    measured_at: WireTimestamp
    received_at: WireTimestamp
    is_replay: bool
    quality_summary: Literal["VALID", "PARTIAL", "ALL_INVALID"]
    quantities: HistoryQuantities


class HistoryQuery(DashboardDTO):
    """Validated initial or continuation history-query fields."""
    start: WireTimestamp = Field(alias="from")
    to: WireTimestamp
    gateway_id: GatewayId | None
    sensor_id: EntityId | None
    page_size: int = Field(ge=1, le=1000)
    order: Literal["asc", "desc"]


class SensorLogsResponse(DashboardDTO):
    """History page with effective filters and an optional signed continuation."""
    query: HistoryQuery
    items: list[SensorEvent] = Field(max_length=1000)
    next_continuation: Annotated[str, Field(min_length=1, max_length=8192)] | None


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


class HistoryResponse(ItemsResponse):
    """Internal history page and continuation metadata before wire serialization."""
    query: dict[str, Any]
    next_continuation: str | None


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


def history_query(
    pairs: QueryPairs,
    now: datetime,
    *,
    body: bytes = b""
) -> dict[str, Any]:
    """Validate either initial bounded history filters or an exclusive continuation token."""
    values = singleton_query(
        pairs,
        {"from", "to", "gateway_id", "sensor_id", "page_size", "order", "continuation"},
        body=body,
    )
    fields = ["continuation"]
    try:
        if "continuation" in values:
            if len(values) != 1 or not values["continuation"]:
                raise ValueError

            return values

        if ("from" in values) != ("to" in values):
            raise Problem(
                "VALIDATION_ERROR",
                errors=[
                    {"field": "to" if "from" in values else "from", "code": "required"}
                ],
            )

        fields = ["from"]
        start = (
            timestamp(values["from"]) if "from" in values else now - timedelta(days=1)
        )
        fields = ["to"]
        end = timestamp(values["to"]) if "to" in values else now
        fields = ["from", "to"]
        if not start < end or end - start > timedelta(days=7):
            raise ValueError

        fields = ["page_size"]
        size = values.get("page_size", "100")
        if (
            not isinstance(size, str)
            or not re.fullmatch(r"[0-9]+", size)
            or len(size.lstrip("0")) > 4
            or not 1 <= int(size.lstrip("0") or "0") <= 1000
        ):
            raise ValueError

        for key in ("gateway_id", "sensor_id"):
            if key in values:
                fields = [key]
                identifier(values[key], 64 if key == "gateway_id" else 128)

        fields = ["order"]
        order = values.get("order", "asc")
        if order not in {"asc", "desc"}:
            raise ValueError

        return {
            "from": start,
            "to": end,
            "gateway_id": values.get("gateway_id"),
            "sensor_id": values.get("sensor_id"),
            "page_size": int(size.lstrip("0")),
            "order": order,
        }
    except ValueError, TypeError, OverflowError:
        raise Problem(
            "VALIDATION_ERROR",
            errors=[
                {
                    "field": field,
                    "code": "invalid_value",
                }
                for field in fields
            ],
        ) from None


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
