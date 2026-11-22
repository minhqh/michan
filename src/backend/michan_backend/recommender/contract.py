"""Closed validation of the AI formatter contract, independent of AI packages."""

import json
from hashlib import sha256
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Intent = Literal[
    "TURN_ON_FAN", "TURN_OFF_FAN", "TURN_ON_LIGHT", "TURN_OFF_LIGHT",
    "OPEN_DOOR", "CLOSE_DOOR",
]
Name = Annotated[str, Field(min_length=1, max_length=128)]


class Closed(BaseModel):
    """Reject coercion, extra fields and non-finite numbers at the HTTP boundary."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False,
                              hide_input_in_errors=True)


class Action(Closed):
    """One catalog action; the action key must describe the same target."""

    device_id: Name
    intent: Intent
    action_key: str = Field(max_length=180)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """Reject mismatched keys and noncanonical identifiers."""
        from michan_backend.dashboard.canonical import identifier

        identifier(self.device_id, 128)
        if self.action_key != f"{self.device_id}:{self.intent}":
            raise ValueError("Inconsistent action")
        return self


class Schedule(Closed):
    """Local wall time interpreted only in Asia/Ho_Chi_Minh."""

    hour: int = Field(ge=0, le=23)
    suggested_minute: int = Field(ge=0, le=59)
    suggested_time: str
    day_scope: Literal["ALL_DAYS", "WEEKDAYS", "WEEKENDS"]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """Reject a display time that disagrees with the actual schedule."""
        if self.suggested_time != f"{self.hour:02d}:{self.suggested_minute:02d}":
            raise ValueError("Inconsistent schedule")
        return self


class Recommendation(Closed):
    """A scheduled single action or an unordered group requiring confirmation."""

    rank: int = Field(ge=1, le=10)
    recommendation_id: str = Field(min_length=1, max_length=512)
    type: Literal["TIME_AUTOMATION", "ACTION_SCENARIO"]
    device_id: Name | None = None
    intent: Intent | None = None
    actions: list[Action] = Field(min_length=1, max_length=8)
    score: float = Field(ge=0, le=1)
    score_metric: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=4096)
    schedule: Schedule | None = None
    signal_sources: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(max_length=8)
    support_count: int = Field(ge=0)
    requires_confirmation: bool

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """Validate every action and enforce actual formatter shapes."""
        if len({a.device_id for a in self.actions}) != len(self.actions):
            raise ValueError("Repeated or conflicting device actions")
        if self.type == "TIME_AUTOMATION":
            action = self.actions[0]
            if (len(self.actions) != 1 or self.schedule is None
                    or self.device_id != action.device_id or self.intent != action.intent):
                raise ValueError("Inconsistent time automation")
        elif (len(self.actions) < 2 or self.schedule is not None
              or self.device_id is not None or self.intent is not None):
            raise ValueError("Inconsistent scenario")
        return self

    def identity(self) -> str:
        """Keep a law stable across reranking, AI IDs and minute estimate drift."""
        value = {"type": self.type, "actions": sorted(a.action_key for a in self.actions)}
        if self.schedule:
            value["hour"] = self.schedule.hour
            value["day_scope"] = self.schedule.day_scope
        return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class RecommendResponse(Closed):
    """Consistent lifecycle result; non-ready results never carry actions."""

    status: Literal["COLD_START", "INSUFFICIENT_DATA", "NO_PATTERNS", "READY", "EMPTY"]
    status_reason: str | None = Field(default=None, max_length=4096)
    recommendations: list[Recommendation] = Field(max_length=10)
    total: int = Field(ge=0, le=10)
    has_recommendations: bool
    schema_scope: Literal["INTERNAL_FORMATTER_V1"]
    metadata: dict[str, Any]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """Reject contradictory counts, lifecycle, duplicate laws or rank gaps."""
        if (self.total != len(self.recommendations)
                or self.has_recommendations != bool(self.total)
                or (self.status == "READY") != bool(self.total)):
            raise ValueError("Inconsistent recommendation result")
        if sorted(r.rank for r in self.recommendations) != list(range(1, self.total + 1)):
            raise ValueError("Invalid ranks")
        if len({r.identity() for r in self.recommendations}) != self.total:
            raise ValueError("Duplicate recommendation law")
        if len({r.recommendation_id for r in self.recommendations}) != self.total:
            raise ValueError("Duplicate recommendation ID")
        if self.status != "EMPTY":
            count = self.metadata.get("valid_command_count")
            if type(count) is not int or count < 0:
                raise ValueError("Invalid observation metadata")
            expected = ("COLD_START" if count == 0 else "INSUFFICIENT_DATA"
                        if count < 10 else None)
            if expected and self.status != expected or not expected and self.status not in {"READY", "NO_PATTERNS"}:
                raise ValueError("Lifecycle disagrees with valid history count")
            if any(r.support_count > count for r in self.recommendations):
                raise ValueError("Support exceeds history")
        return self
