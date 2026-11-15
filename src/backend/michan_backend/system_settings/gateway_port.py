"""DRAFT-MOCK settings snapshots and receipts. The transport adapter authenticates the Gateway."""
from contextlib import AbstractContextManager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_serializer

from .schemas import Temperature, temperature_tenths


class GatewayProjection(BaseModel):
    """Immutable subset of home settings consumed by the Gateway."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    automation_mode: Literal["Suggest", "Auto"]
    temperature_threshold: Temperature

    @field_serializer("temperature_threshold", when_used="json")
    def serialize_temperature(self, value: int | Decimal) -> float:
        """Convert validated integer tenths to the wire JSON number."""
        return temperature_tenths(value) / 10


class GatewaySnapshot(BaseModel):
    """Versioned desired-settings envelope for an authenticated Gateway."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    type: Literal["settings.snapshot"]
    schema_version: StrictInt = Field(ge=1, le=1)
    gateway_id: str = Field(min_length=1, max_length=64)
    config_version: StrictInt = Field(ge=1)
    settings: GatewayProjection


class GatewayReceipt(BaseModel):
    """Strict acknowledgement of one applied Gateway settings version."""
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
    """Connection-authority gate and post-commit transport notification contract."""
    def current_connection(
        self,
        context: GatewayConnectionContext
    ) -> AbstractContextManager[None]:
        """Validate identity/current connection and hold replacement until callback finishes."""
        ...

    def notify_settings_available(self, gateway_id: str) -> None:
        """Best-effort hint after commit. Adapter reads latest when it dispatches."""
        ...


class GatewaySettingsPort(Protocol):
    """Service callbacks available to the authenticated transport adapter."""
    def read_latest_gateway_snapshot(self, gateway_id: str) -> GatewaySnapshot:
        """Read the latest desired settings for the configured Gateway."""
        ...

    def gateway_connection_ready(
        self,
        context: GatewayConnectionContext
    ) -> GatewaySnapshot:
        """Reset connection receipt state and return the current desired snapshot."""
        ...

    def record_gateway_receipt(
        self,
        context: GatewayConnectionContext,
        payload: dict[str, Any]
    ) -> ReceiptResult:
        """Validate and persist a receipt under the adapter's connection authority."""
        ...
