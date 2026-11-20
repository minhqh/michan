from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class CommandHistoryItem(BaseModel):
    """Một bản ghi lịch sử điều khiển thiết bị Backend gửi sang cho AI."""

    command_id: str | None = Field(default=None, description="ID duy nhất của lệnh điều khiển")
    device_id: str = Field(..., min_length=1, description="Mã thiết bị (vd: fan-01, led-01, door-01)")
    intent: str = Field(..., min_length=1, description="Hành động điều khiển (vd: TURN_ON_FAN)")
    timestamp: str = Field(..., min_length=1, description="Thời gian ISO-8601 có kèm múi giờ (vd: 2026-11-10T07:15:00+07:00)")
    status: str = Field(default="SUCCEEDED", description="Trạng thái thực thi lệnh")
    source: str = Field(default="VOICE", description="Nguồn phát sinh lệnh (VOICE, APP, RECOMMENDER, TEMP_RULE...)")

    @field_validator("timestamp")
    @classmethod
    def validate_timezone_aware_timestamp(cls, value: str) -> str:
        raw = value.strip()
        if not raw:
            raise ValueError("timestamp không được để trống.")
        normalized = f"{raw[:-1]}+00:00" if raw.endswith(("Z", "z")) else raw
        try:
            dt = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError(f"timestamp '{value}' không đúng định dạng ISO-8601.") from exc
        if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
            raise ValueError(
                f"timestamp '{value}' thiếu múi giờ (bắt buộc timezone-aware ISO-8601, vd: +07:00 hoặc Z)."
            )
        return raw


class RecommendRequest(BaseModel):
    """Payload đầu vào cho endpoint POST /recommend."""

    command_history: list[CommandHistoryItem] = Field(
        default_factory=list,
        description="Danh sách lịch sử điều khiển thiết bị (khuyến nghị 14-30 ngày gần nhất)",
    )
    observation_days: int | None = Field(
        default=None,
        ge=1,
        le=365,
        description="Số ngày cửa sổ quan sát tùy chọn (để trống sẽ tự tính theo dữ liệu)",
    )
    max_recommendations: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Số lượng đề xuất tối đa trả về",
    )


class FormattedActionResponse(BaseModel):
    device_id: str
    intent: str
    action_key: str


class RecommendationItemResponse(BaseModel):
    rank: int
    recommendation_id: str
    type: str
    device_id: str | None = None
    intent: str | None = None
    actions: list[FormattedActionResponse]
    score: float
    score_metric: str
    reason: str
    schedule: dict[str, Any] | None = None
    signal_sources: list[str]
    support_count: int
    requires_confirmation: bool = False


class RecommendResponse(BaseModel):
    """Payload đầu ra chuẩn hóa từ endpoint POST /recommend."""

    status: Literal["COLD_START", "INSUFFICIENT_DATA", "NO_PATTERNS", "READY", "EMPTY"]
    status_reason: str | None = None
    recommendations: list[RecommendationItemResponse] = Field(default_factory=list)
    total: int
    has_recommendations: bool
    schema_scope: str = "INTERNAL_FORMATTER_V1"
    metadata: dict[str, Any] = Field(default_factory=dict)