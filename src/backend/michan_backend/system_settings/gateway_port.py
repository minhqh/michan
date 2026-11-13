"""DRAFT-MOCK settings snapshots and receipts. The transport adapter authenticates the Gateway."""
from contextlib import AbstractContextManager
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_serializer

from .schemas import Temperature, temperature_tenths


class GatewayProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    automation_mode: Literal["Suggest", "Auto"]
    temperature_threshold: Temperature

    @field_serializer("temperature_threshold", when_used="json")
    def serialize_temperature(self, value: int | Decimal) -> float:
        return temperature_tenths(value) / 10


class GatewaySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["settings.snapshot"]
    schema_version: StrictInt = Field(ge=1, le=1)
    gateway_id: str = Field(min_length=1, max_length=64)
    config_version: StrictInt = Field(ge=1)
    settings: GatewayProjection


class GatewayReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["settings.applied"]
    schema_version: StrictInt = Field(ge=1, le=1)
    gateway_id: str = Field(min_length=1, max_length=64)
    config_version: StrictInt = Field(ge=1)


@dataclass(frozen=True)
class GatewayConnectionContext:
    """Adapter-owned identity after authentication, checked under its connection lock."""
    gateway_id: str
    connection_id: str


class InvalidGatewayConnection(Exception):
    """The adapter cannot authorize this context as its current connection."""


ReceiptResult = Literal["accepted", "duplicate", "stale", "invalid"]


class GatewayAdapterPort(Protocol):
    def current_connection(self, context: GatewayConnectionContext) -> AbstractContextManager[None]:
        """Validate identity/current connection and hold replacement until callback finishes."""
        ...

    def notify_settings_available(self, gateway_id: str) -> None:
        """Best-effort hint after commit. Adapter reads latest when it dispatches."""
        ...


class GatewaySettingsPort(Protocol):
    def read_latest_gateway_snapshot(self, gateway_id: str) -> GatewaySnapshot: ...
    def gateway_connection_ready(self, context: GatewayConnectionContext) -> GatewaySnapshot: ...
    def record_gateway_receipt(self, context: GatewayConnectionContext, payload: dict) -> ReceiptResult: ...
