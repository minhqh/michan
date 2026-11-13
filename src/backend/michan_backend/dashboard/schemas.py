"""Dashboard DTOs and strict post-admission query parsing."""

import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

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
    str, Field(pattern=TIMESTAMP_PATTERN, json_schema_extra={"format": "date-time"})
]


class DashboardDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, regex_engine="python-re")


class Connection(DashboardDTO):
    status: Literal["ONLINE", "OFFLINE", "UNKNOWN"]
    observed_at: WireTimestamp | None
    last_seen: WireTimestamp | None


class Gateway(DashboardDTO):
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    connection: Connection


class Device(DashboardDTO):
    device_id: EntityId
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    type: Literal["FAN", "SERVO", "LED"]
    confirmed_state: Literal["ON", "OFF", "OPEN", "CLOSED", "UNKNOWN"]
    last_updated: WireTimestamp | None
    last_command_id: EntityId | None
    manual_override_until: WireTimestamp | None


class GatewaysResponse(DashboardDTO):
    items: list[Gateway]


class DevicesResponse(DashboardDTO):
    items: list[Device]


# Decimal values are emitted as unquoted JSON numbers by DashboardResponse.
WireNumber = Annotated[Decimal, WithJsonSchema({"type": "number"})]
Unit = Literal["Cel", "%", "raw", "state"]
QualityReason = Literal[
    "MISSING", "NULL_VALUE", "WRONG_TYPE", "NON_FINITE", "OUT_OF_RANGE", "NON_INTEGER"
]


class Source(DashboardDTO):
    event_id: EntityId
    measured_at: WireTimestamp
    received_at: WireTimestamp


class QuantityError(DashboardDTO):
    source: Source
    quality: Literal["MISSING", "INVALID"]
    reason: QualityReason


class LatestQuantity(DashboardDTO):
    value: WireNumber | None
    unit: Unit | None
    source: Source | None
    freshness: Literal["FRESH", "STALE", "NO_DATA", "UNKNOWN"]
    freshness_reason: Literal["FUTURE_CLOCK_ANOMALY"] | None
    quality: Literal["VALID", "MISSING", "INVALID", "UNKNOWN", "NOT_APPLICABLE"]
    error: QuantityError | None


class LatestQuantities(DashboardDTO):
    temperature: LatestQuantity
    humidity: LatestQuantity
    light: LatestQuantity
    door_open: LatestQuantity


class LatestSensor(DashboardDTO):
    sensor_id: EntityId
    gateway_id: GatewayId
    name: str = Field(min_length=1, max_length=128)
    type: Literal["DHT11", "LDR", "REED"]
    quantities: LatestQuantities


class LatestSensorsResponse(DashboardDTO):
    evaluated_at: WireTimestamp
    max_sensor_age_seconds: int = Field(ge=1, le=3600)
    items: list[LatestSensor]


class HistoryQuantity(DashboardDTO):
    value: WireNumber | None
    unit: Unit | None
    quality: Literal["VALID", "MISSING", "INVALID", "NOT_APPLICABLE"]
    reason: QualityReason | None


class HistoryQuantities(DashboardDTO):
    temperature: HistoryQuantity
    humidity: HistoryQuantity
    light: HistoryQuantity
    door_open: HistoryQuantity


class SensorEvent(DashboardDTO):
    gateway_id: GatewayId
    event_id: EntityId
    sensor_id: EntityId
    measured_at: WireTimestamp
    received_at: WireTimestamp
    is_replay: bool
    quality_summary: Literal["VALID", "PARTIAL", "ALL_INVALID"]
    quantities: HistoryQuantities


class HistoryQuery(DashboardDTO):
    start: WireTimestamp = Field(alias="from")
    to: WireTimestamp
    gateway_id: GatewayId | None
    sensor_id: EntityId | None
    page_size: int = Field(ge=1, le=1000)


class SensorLogsResponse(DashboardDTO):
    query: HistoryQuery
    items: list[SensorEvent] = Field(max_length=1000)
    next_continuation: Annotated[str, Field(min_length=1, max_length=8192)] | None


class QuantityDomain(TypedDict):
    quantity: str
    unit: str
    numeric_kind: Literal["number", "integer"]
    minimum: Decimal
    maximum: Decimal


class ClassifiedQuantity(TypedDict):
    quantity: str
    value_text: str | None
    quality: Literal["VALID", "MISSING", "INVALID"]
    reason: str | None


class DiagnosticIssue(TypedDict):
    path: str
    reason: str


class EventSummary(TypedDict):
    gateway_id: str
    event_id: str
    sensor_id: str
    measured_at: datetime
    received_at: datetime
    is_replay: bool
    quality_summary: str


class IngestionResult(TypedDict):
    disposition: str
    event: NotRequired[EventSummary]
    attempt_id: NotRequired[str]
    received_at: NotRequired[datetime]
    issues: NotRequired[list[DiagnosticIssue]]


class ItemsResponse(TypedDict):
    items: list[dict[str, Any]]


class LatestResponse(ItemsResponse):
    evaluated_at: str
    max_sensor_age_seconds: int


class HistoryResponse(ItemsResponse):
    query: dict[str, Any]
    next_continuation: str | None


def singleton_query(
    pairs: QueryPairs, allowed: set[str], *, body: bytes = b""
) -> dict[str, str]:
    result = {}
    for key, value in pairs:
        if key not in allowed:
            raise Problem(
                "VALIDATION_ERROR", errors=[{"field": "query", "code": "unknown_field"}]
            )
        if key in result:
            raise Problem(
                "VALIDATION_ERROR", errors=[{"field": key, "code": "invalid_value"}]
            )
        result[key] = value
    if body:
        raise Problem(
            "VALIDATION_ERROR", errors=[{"field": "body", "code": "invalid_value"}]
        )
    return result


def history_query(
    pairs: QueryPairs, now: datetime, *, body: bytes = b""
) -> dict[str, Any]:
    values = singleton_query(
        pairs,
        {"from", "to", "gateway_id", "sensor_id", "page_size", "continuation"},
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
        return {
            "from": start,
            "to": end,
            "gateway_id": values.get("gateway_id"),
            "sensor_id": values.get("sensor_id"),
            "page_size": int(size.lstrip("0")),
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
    pairs: QueryPairs, *, body: bytes = b"", devices_only: bool = False
) -> dict[str, str]:
    limits = (
        {"gateway_id": 64} if devices_only else {"gateway_id": 64, "sensor_id": 128}
    )
    result = singleton_query(pairs, set(limits), body=body)
    for key, value in result.items():
        try:
            identifier(value, limits[key])
        except ValueError:
            raise Problem(
                "VALIDATION_ERROR", errors=[{"field": key, "code": "invalid_value"}]
            ) from None
    return result
