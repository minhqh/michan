from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from src.recommender.data_processor import VALID_CONTROL_INTENTS
from src.recommender.recommendation_engine import (
    EngineResult,
    IntermediateRecommendation,
)

INTERNAL_FORMATTER_SCHEMA = "INTERNAL_FORMATTER_V1"


@dataclass(frozen=True)
class FormattedAction:
    """Một hành động điều khiển thiết bị đã được chuẩn hóa."""

    device_id: str
    intent: str
    action_key: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class FormattedRecommendation:
    """Cấu trúc chuẩn hóa thống nhất của một đề xuất sau khi qua ResultFormatter."""

    rank: int
    recommendation_id: str
    type: str
    device_id: str | None
    intent: str | None
    actions: list[FormattedAction]
    score: float
    score_metric: str
    reason: str
    schedule: dict[str, Any] | None
    signal_sources: list[str]
    support_count: int
    requires_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "recommendation_id": self.recommendation_id,
            "type": self.type,
            "device_id": self.device_id,
            "intent": self.intent,
            "actions": [action.to_dict() for action in self.actions],
            "score": self.score,
            "score_metric": self.score_metric,
            "reason": self.reason,
            "schedule": copy.deepcopy(self.schedule),
            "signal_sources": list(self.signal_sources),
            "support_count": self.support_count,
            "requires_confirmation": self.requires_confirmation,
        }


@dataclass(frozen=True)
class FormattedRecommendationResult:
    """Kết quả đầu ra chuẩn hóa của pipeline Recommender nội bộ."""

    status: str
    status_reason: str | None
    recommendations: list[FormattedRecommendation]
    total: int
    has_recommendations: bool
    schema_scope: str = INTERNAL_FORMATTER_SCHEMA
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "status_reason": self.status_reason,
            "recommendations": [item.to_dict() for item in self.recommendations],
            "total": self.total,
            "has_recommendations": self.has_recommendations,
            "schema_scope": self.schema_scope,
            "metadata": copy.deepcopy(self.metadata),
        }


class ResultFormatter:
    """
    Chuẩn hóa kết quả từ RecommendationEngine thành định dạng nhất quán:
    - Không phân tích lại lịch sử, không sinh thêm đề xuất, không quyết định thực thi.
    - Kiểm tra tính hợp lệ của device_id, intent, score và reason.
    - Bảo toàn nguyên vẹn thứ tự xếp hạng, nội dung gốc và metadata từ Engine.
    """

    @staticmethod
    def _validate_non_empty_str(value: Any, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Trường '{field_name}' bắt buộc phải là chuỗi không rỗng.")
        return value

    @staticmethod
    def _validate_score(raw_score: Any) -> float:
        if raw_score is None or isinstance(raw_score, bool):
            raise ValueError("Điểm số (score) không hợp lệ hoặc bị thiếu.")
        if not isinstance(raw_score, (int, float)):
            raise TypeError(
                f"Điểm số (score) phải là kiểu số (int/float), nhận được {type(raw_score).__name__}."
            )
        score = float(raw_score)
        if not math.isfinite(score) or not (0.0 <= score <= 1.0):
            raise ValueError(
                f"Điểm số (score={score}) phải là số hữu hạn nằm trong khoảng [0.0, 1.0]."
            )
        return score

    def _validate_and_normalize_actions(
        self,
        raw_actions: Any,
    ) -> list[FormattedAction]:
        if isinstance(raw_actions, (str, bytes)) or not isinstance(
            raw_actions, Sequence
        ):
            raise ValueError("Đề xuất phải có danh sách 'actions' hợp lệ.")
        if len(raw_actions) == 0:
            raise ValueError("Danh sách 'actions' của đề xuất không được rỗng.")

        formatted_actions: list[FormattedAction] = []
        for idx, action in enumerate(raw_actions):
            if not isinstance(action, Mapping):
                raise TypeError(
                    f"Phần tử action tại vị trí {idx} phải là dictionary/Mapping."
                )

            device_id = self._validate_non_empty_str(
                action.get("device_id"),
                f"actions[{idx}].device_id",
            )
            intent = self._validate_non_empty_str(
                action.get("intent"),
                f"actions[{idx}].intent",
            )
            if intent not in VALID_CONTROL_INTENTS:
                raise ValueError(
                    f"Intent '{intent}' tại actions[{idx}] không thuộc tập điều khiển hợp lệ."
                )

            formatted_actions.append(
                FormattedAction(
                    device_id=device_id,
                    intent=intent,
                    action_key=f"{device_id}:{intent}",
                )
            )

        return formatted_actions

    def format_item(
        self,
        item: IntermediateRecommendation | Mapping[str, Any],
        rank: int = 1,
    ) -> FormattedRecommendation:
        """Chuẩn hóa và kiểm tra hợp lệ một đề xuất đơn lẻ mà không làm đổi nội dung gốc."""
        if isinstance(rank, bool) or not isinstance(rank, int) or rank <= 0:
            raise ValueError("Thứ tự xếp hạng (rank) phải là số nguyên dương >= 1.")

        if isinstance(item, IntermediateRecommendation):
                    raw_id = getattr(item, "rec_id", None) or getattr(
                        item, "recommendation_id", None
                    )
                    rec_id = self._validate_non_empty_str(raw_id, "recommendation_id")

                    raw_type = (
                        getattr(item, "rec_type", None)
                        or getattr(item, "recommendation_type", None)
                        or getattr(item, "type", None)
                    )
                    rec_type = self._validate_non_empty_str(raw_type, "type")

                    raw_actions = getattr(item, "actions", None)
                    if (
                        not raw_actions
                        and getattr(item, "device_id", None)
                        and getattr(item, "intent", None)
                    ):
                        raw_actions = [
                            {"device_id": item.device_id, "intent": item.intent}
                        ]
                    actions = self._validate_and_normalize_actions(raw_actions)

                    raw_score = next(
                        (
                            getattr(item, attr)
                            for attr in ("score", "primary_metric_value", "confidence")
                            if getattr(item, attr, None) is not None
                        ),
                        None,
                    )
                    score = self._validate_score(raw_score)

                    default_metric = (
                        "pattern_score" if rec_type == "TIME_AUTOMATION" else "confidence"
                    )
                    raw_metric = next(
                        (
                            getattr(item, attr)
                            for attr in (
                                "score_metric",
                                "primary_metric_name",
                                "metric_name",
                            )
                            if getattr(item, attr, None) is not None
                        ),
                        default_metric,
                    )
                    score_metric = self._validate_non_empty_str(
                        raw_metric, "score_metric"
                    )

                    raw_reason = next(
                        (
                            getattr(item, attr)
                            for attr in (
                                "reason",
                                "reason_summary",
                                "explanation",
                                "description",
                            )
                            if getattr(item, attr, None) is not None
                        ),
                        None,
                    )
                    reason = self._validate_non_empty_str(raw_reason, "reason")

                    raw_schedule = getattr(item, "schedule", None)
                    schedule = (
                        copy.deepcopy(dict(raw_schedule))
                        if raw_schedule is not None
                        else None
                    )

                    raw_sources = getattr(item, "signal_sources", None)
                    if raw_sources is None:
                        raw_sources = (
                            ["time_pattern"]
                            if rec_type == "TIME_AUTOMATION"
                            else ["association_rule"]
                        )
                    signal_sources = [str(src) for src in raw_sources]

                    raw_support = getattr(item, "support_count", None)
                    if raw_support is None:
                        raw_support = getattr(item, "occurrences", 1)
                    support_count = int(raw_support)

        elif isinstance(item, Mapping):
            raw_id = item.get("recommendation_id") or f"rec-{rank}"
            rec_id = self._validate_non_empty_str(raw_id, "recommendation_id")

            raw_type = (
                item.get("recommendation_type")
                or item.get("type")
                or "SINGLE_ACTION"
            )
            rec_type = self._validate_non_empty_str(raw_type, "type")

            if "actions" in item and item["actions"] is not None:
                raw_actions = item["actions"]
            else:
                raw_actions = [
                    {
                        "device_id": item.get("device_id"),
                        "intent": item.get("intent"),
                    }
                ]
            actions = self._validate_and_normalize_actions(raw_actions)

            raw_score = (
                item["primary_metric_value"]
                if "primary_metric_value" in item
                else item.get("score")
            )
            score = self._validate_score(raw_score)

            raw_metric = (
                item.get("primary_metric_name")
                or item.get("score_metric")
                or "score"
            )
            score_metric = self._validate_non_empty_str(raw_metric, "score_metric")

            raw_reason = (
                item["reason_summary"]
                if "reason_summary" in item
                else item.get("reason")
            )
            reason = self._validate_non_empty_str(raw_reason, "reason")

            raw_schedule = item.get("schedule")
            if raw_schedule is not None and not isinstance(raw_schedule, Mapping):
                raise TypeError("Trường 'schedule' phải là dictionary hoặc None.")
            schedule = (
                copy.deepcopy(dict(raw_schedule))
                if raw_schedule is not None
                else None
            )

            raw_sources = item.get("signal_sources", [])
            if isinstance(raw_sources, (str, bytes)) or not isinstance(
                raw_sources, Sequence
            ):
                raise TypeError("Trường 'signal_sources' phải là Sequence[str].")
            signal_sources = [str(src) for src in raw_sources]

            raw_support = item.get("support_count", 0)
            if isinstance(raw_support, bool) or not isinstance(raw_support, int):
                raise TypeError("Trường 'support_count' phải là số nguyên (int).")
            support_count = raw_support

        else:
            raise TypeError(
                "Đề xuất đầu vào phải là IntermediateRecommendation hoặc Mapping."
            )

        single_device_id = actions[0].device_id if len(actions) == 1 else None
        single_intent = actions[0].intent if len(actions) == 1 else None

        raw_confirm = (
            getattr(item, "requires_confirmation", False)
            if isinstance(item, IntermediateRecommendation)
            else item.get("requires_confirmation", False)
        )
        is_door_action = any(
            act.device_id.lower().startswith("door") or "DOOR" in act.intent.upper()
            for act in actions
        )
        requires_confirmation = bool(raw_confirm) or is_door_action

        return FormattedRecommendation(
            rank=rank,
            recommendation_id=rec_id,
            type=rec_type,
            device_id=single_device_id,
            intent=single_intent,
            actions=actions,
            score=score,
            score_metric=score_metric,
            reason=reason,
            schedule=schedule,
            signal_sources=signal_sources,
            support_count=support_count,
            requires_confirmation=requires_confirmation,
        )

    def format_recommendations(
        self,
        items: Sequence[IntermediateRecommendation | Mapping[str, Any]] | None,
    ) -> list[FormattedRecommendation]:
        """Chuẩn hóa danh sách đề xuất và giữ nguyên tuyệt đối thứ tự xếp hạng từ Engine."""
        if items is None:
            return []
        if isinstance(items, (str, bytes)) or not isinstance(items, Sequence):
            raise TypeError("Danh sách đề xuất phải là một Sequence hoặc None.")

        return [
            self.format_item(item, rank=idx)
            for idx, item in enumerate(items, start=1)
        ]

    def validate_output(
        self,
        output: FormattedRecommendationResult | Mapping[str, Any],
    ) -> None:        
        """Kiểm tra tính nhất quán của gói kết quả sau khi chuẩn hóa."""
        if isinstance(output, FormattedRecommendationResult):
            data = output.to_dict()
        elif isinstance(output, Mapping):
            data = dict(output)
        else:
            raise TypeError(
                "Output cần kiểm tra phải là FormattedRecommendationResult hoặc Mapping."
            )

        def _assert_json_finite(val: Any, path: str) -> None:
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"Giá trị số tại '{path}' phải hữu hạn (không chấp nhận NaN/Inf).")
            if isinstance(val, Mapping):
                for k, v in val.items():
                    _assert_json_finite(v, f"{path}.{k}")
            elif isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                for idx, v in enumerate(val):
                    _assert_json_finite(v, f"{path}[{idx}]")

        _assert_json_finite(data, "output")

        required_top_keys = {
            "status",
            "recommendations",
            "total",
            "has_recommendations",
        }
        missing = required_top_keys - set(data.keys())
        if missing:
            raise ValueError(f"Output thiếu các trường bắt buộc: {sorted(missing)}")

        recs = data["recommendations"]
        if not isinstance(recs, list):
            raise TypeError("Trường 'recommendations' phải là list.")

        total = data["total"]
        if isinstance(total, bool) or not isinstance(total, int) or total != len(recs):
            raise ValueError(
                f"Trường 'total' ({total}) không khớp số lượng đề xuất thực tế ({len(recs)})."
            )

        if data["has_recommendations"] is not (total > 0):
            raise ValueError("Cờ 'has_recommendations' không nhất quán với 'total'.")

        for expected_rank, rec in enumerate(recs, start=1):
            if not isinstance(rec, Mapping):
                raise TypeError("Mỗi phần tử trong 'recommendations' phải là dict.")
            if rec.get("rank") != expected_rank:
                raise ValueError(
                    f"Thứ tự xếp hạng bị lệch tại vị trí {expected_rank}: nhận rank={rec.get('rank')}."
                )
            self.format_item(rec, rank=expected_rank)

    def format(
        self,
        engine_output: (
            EngineResult
            | Sequence[IntermediateRecommendation | Mapping[str, Any]]
            | None
        ),
    ) -> FormattedRecommendationResult:
        """
        Điểm vào chính của ResultFormatter:
        Nhận EngineResult (hoặc danh sách đề xuất / None) và trả về FormattedRecommendationResult.
        """
        if engine_output is None:
            result = FormattedRecommendationResult(
                status="EMPTY",
                status_reason="Không nhận được dữ liệu đề xuất đầu vào.",
                recommendations=[],
                total=0,
                has_recommendations=False,
                metadata={},
            )
            self.validate_output(result)
            return result

        if isinstance(engine_output, EngineResult):
            formatted_list = self.format_recommendations(engine_output.recommendations)
            result = FormattedRecommendationResult(
                status=engine_output.status,
                status_reason=engine_output.status_reason,
                recommendations=formatted_list,
                total=len(formatted_list),
                has_recommendations=len(formatted_list) > 0,
                metadata=copy.deepcopy(engine_output.metadata),
            )
            self.validate_output(result)
            return result

        if isinstance(engine_output, (str, bytes)) or not isinstance(
            engine_output, Sequence
        ):
            raise TypeError(
                "engine_output phải là EngineResult, Sequence đề xuất hoặc None."
            )

        formatted_list = self.format_recommendations(engine_output)
        has_items = len(formatted_list) > 0
        result = FormattedRecommendationResult(
            status="READY" if has_items else "EMPTY",
            status_reason=None if has_items else "Danh sách đề xuất rỗng.",
            recommendations=formatted_list,
            total=len(formatted_list),
            has_recommendations=has_items,
            metadata={},
        )
        self.validate_output(result)
        return result


if __name__ == "__main__":
    from src.recommender.association_analyzer import AssociationAnalyzer
    from src.recommender.data_processor import DataProcessor
    from src.recommender.frequency_analyzer import FrequencyAnalyzer
    from src.recommender.recommendation_engine import RecommendationEngine
    from src.recommender.time_pattern_analyzer import TimePatternAnalyzer

    sample_csv = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "recommender_samples"
        / "command_history.csv"
    )
    dp = DataProcessor()
    df_clean, txs, _ = dp.process(dp.load_csv(sample_csv))

    freq = FrequencyAnalyzer().analyze(df_clean)
    patterns = TimePatternAnalyzer().analyze(df_clean)
    rules = AssociationAnalyzer().analyze(txs)

    engine_out = RecommendationEngine().generate(freq, patterns, rules)
    formatted = ResultFormatter().format(engine_out)

    print("=== KẾT QUẢ SAU RESULT FORMATTER ===")
    print(f"- Status:              {formatted.status}")
    print(f"- Total:               {formatted.total}")
    print(f"- Has recommendations: {formatted.has_recommendations}")
    print(f"- Schema scope:        {formatted.schema_scope}")
    print(f"- Metadata:            {formatted.metadata}")
    for item in formatted.recommendations:
        print(
            f"  #{item.rank:2d} [{item.type}] id={item.recommendation_id} | "
            f"device={item.device_id} | intent={item.intent} | "
            f"actions={len(item.actions)} | score={item.score:.4f} ({item.score_metric})"
        )
        print(f"      reason: {item.reason}")