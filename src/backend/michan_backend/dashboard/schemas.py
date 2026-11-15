"""Dashboard DTOs and strict post-admission query parsing."""

from collections.abc import Iterable
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from michan_backend.common.errors import Problem

from .canonical import identifier

QueryPairs = Iterable[tuple[str, str]]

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


class ItemsResponse(TypedDict):
    """Internal collection projection returned before HTTP DTO validation."""
    items: list[dict[str, Any]]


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
