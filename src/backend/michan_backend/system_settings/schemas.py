"""Exact JSON-number validation; float is never accepted at the input boundary."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    WithJsonSchema,
    model_validator,
)

FIELDS = (
    "automation_mode",
    "temperature_threshold",
    "away_mode",
    "confirm_override_enabled",
    "max_sensor_age_seconds",
    "suggestion_ttl_seconds"
)


def temperature_tenths(value: object) -> int:
    """Validate a finite JSON number and convert exact tenths to integer storage."""
    if type(value) not in (int, Decimal):
        raise ValueError("Temperature must be a JSON number")

    decimal = Decimal(value) if type(value) is int else value
    if not decimal.is_finite() or decimal < Decimal(0) or decimal > Decimal(50):
        raise ValueError("Temperature is outside range")

    _sign, digits, exponent = decimal.as_tuple()
    if not any(digits):
        return 0

    digits = list(digits)
    while digits[-1] == 0:
        digits.pop()
        exponent += 1

    if exponent < -1:
        raise ValueError("Temperature requires exact tenths")

    # Only after exact range/precision checks; coefficient is now at most 3 digits.
    coefficient = 0
    for digit in digits:
        coefficient = coefficient * 10 + digit

    return coefficient * 10 ** (exponent + 1)


def exact_temperature[T](value: T) -> T:
    """Validate exact temperature precision while preserving the input value."""
    temperature_tenths(value)
    return value


Temperature = Annotated[
    int | Decimal,
    BeforeValidator(exact_temperature),
    WithJsonSchema({"type": "number", "minimum": 0, "maximum": 50, "multipleOf": 0.1})
]


def patch_schema(schema: dict[str, Any]) -> None:
    """Describe a nonempty partial patch without advertising omitted fields as null."""
    schema["minProperties"] = 2
    for prop in schema.get("properties", {}).values():
        if prop.get("default", False) is None:
            prop.pop("default")


class SettingsPatch(BaseModel):
    """Version-checked partial settings update; omission differs from explicit null."""
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        hide_input_in_errors=True,
        json_schema_extra=patch_schema
    )

    expected_version: StrictInt = Field(ge=1)
    # Defaults represent omitted fields only; explicitly supplied null fails validation.
    automation_mode: Literal["Suggest", "Auto"] = None
    temperature_threshold: Temperature = None
    away_mode: StrictBool = None
    confirm_override_enabled: StrictBool = None
    max_sensor_age_seconds: StrictInt = Field(default=None, ge=1, le=3600)
    suggestion_ttl_seconds: StrictInt = Field(default=None, ge=1, le=3600)

    @model_validator(mode="after")
    def require_setting(self) -> Self:
        """Reject patches that contain only the expected version."""
        if not self.model_fields_set.intersection(FIELDS):
            raise ValueError("At least one setting is required")

        return self

    def storage_values(self) -> dict[str, str | int | bool]:
        """Return only supplied settings, converting temperature to integer tenths."""
        values = {
            name: getattr(self, name)
            for name in FIELDS
            if name in self.model_fields_set
        }
        if "temperature_threshold" in values:
            values["temperature_threshold_tenths"] = temperature_tenths(values.pop("temperature_threshold"))

        return values


class GatewaySyncResponse(BaseModel):
    """Desired and acknowledged Gateway versions with the latest receipt time."""
    model_config = ConfigDict(extra="forbid")

    gateway_id: str = Field(min_length=1, max_length=64)
    status: Literal["PENDING", "SYNCED"]
    desired_gateway_version: int = Field(ge=1)
    acknowledged_gateway_version: int | None = Field(ge=1)
    last_ack_at: Annotated[datetime, Field(json_schema_extra={"pattern": "Z$"})] | None


class SettingsResponse(BaseModel):
    """Public singleton settings with update provenance and Gateway-sync status."""
    model_config = ConfigDict(extra="forbid")

    automation_mode: Literal["Suggest", "Auto"]
    temperature_threshold: float = Field(ge=0, le=50, multiple_of=0.1)
    away_mode: bool
    confirm_override_enabled: bool
    max_sensor_age_seconds: int = Field(ge=1, le=3600)
    suggestion_ttl_seconds: int = Field(ge=1, le=3600)
    settings_version: int = Field(ge=1)
    updated_by: UUID
    updated_at: datetime = Field(json_schema_extra={"pattern": "Z$"})
    gateway_sync: GatewaySyncResponse
