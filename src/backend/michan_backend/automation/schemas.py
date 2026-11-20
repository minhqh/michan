"""Public suggestion projections and supported lifecycle states."""

from typing import Literal

from pydantic import Field

from michan_backend.dashboard.schemas import DashboardDTO, EntityId, WireTimestamp

STATUSES = ["PENDING", "CONFIRMED", "DECLINED", "EXPIRED", "AUTO_DISPATCHED", "SKIPPED"]


class SuggestionDTO(DashboardDTO):
    """Public proposal state, expiration, decision actor and command linkage."""
    suggestion_id: str = Field(json_schema_extra={"format": "uuid"})
    source: Literal["TEMP_RULE", "RECOMMENDER"]
    device_id: EntityId
    intent: Literal[
        "TURN_ON_FAN",
        "TURN_OFF_FAN",
        "TURN_ON_LIGHT",
        "TURN_OFF_LIGHT",
        "OPEN_DOOR",
        "CLOSE_DOOR",
    ]
    created_at: WireTimestamp
    expires_at: WireTimestamp
    status: Literal[
        "PENDING",
        "CONFIRMED",
        "DECLINED",
        "EXPIRED",
        "AUTO_DISPATCHED",
        "SKIPPED"
    ]
    version: int = Field(ge=1)
    decided_by: str | None
    decided_at: WireTimestamp | None
    cmd_id: str | None
    reason: str | None


class SuggestionList(DashboardDTO):
    """Status-filtered suggestion page with total count and pagination bounds."""
    items: list[SuggestionDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0, le=1000000)
