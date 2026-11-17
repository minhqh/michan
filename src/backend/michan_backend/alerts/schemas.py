"""Public alert and alarm-delivery response models."""

from typing import Literal

from pydantic import Field

from michan_backend.dashboard.schemas import DashboardDTO, WireTimestamp

STATUSES = ["ACTIVE", "RESOLVED"]


class AlertDTO(DashboardDTO):
    """Public alert episode with source, lifecycle timestamps and version."""
    alert_id: str = Field(json_schema_extra={"format": "uuid"})
    kind: Literal["SECURITY", "GATEWAY_OFFLINE", "SENSOR_FAULT"]
    source_id: str
    status: Literal["ACTIVE", "RESOLVED"]
    created_at: WireTimestamp
    resolved_at: WireTimestamp | None
    version: int = Field(ge=1)


class AlarmOutputDTO(DashboardDTO):
    """Desired alarm/delivery projection without claiming hardware verification."""
    desired: Literal["ACTIVE", "INACTIVE"]
    version: int = Field(ge=1)
    delivered_version: int = Field(ge=0)
    delivery_status: Literal["PENDING", "SIMULATED", "UNSUPPORTED", "UNKNOWN"]
    hardware_verified: Literal[False]


class AlertList(DashboardDTO):
    """Status-filtered alerts plus the current Gateway alarm-output projection."""
    items: list[AlertDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0, le=1000000)
    alarm_output: AlarmOutputDTO | None
