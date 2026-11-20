from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.recommendation_engine import (
    EngineResult,
    IntermediateRecommendation,
    RecommendationEngine,
)
from src.recommender.result_formatter import (
    INTERNAL_FORMATTER_SCHEMA,
    ResultFormatter,
)
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer


def _make_intermediate_rec(
    rec_id: str = "time:fan-01:TURN_ON_FAN:13:ALL_DAYS",
    rec_type: str = "TIME_AUTOMATION",
    actions: list[dict[str, str]] | None = None,
    score: float = 0.85,
    metric_name: str = "pattern_score",
    reason: str = "Hành động TURN_ON_FAN trên fan-01 lặp lại lúc 13:28.",
    schedule: dict[str, object] | None = None,
) -> IntermediateRecommendation:
    default_actions = [
        {
            "device_id": "fan-01",
            "intent": "TURN_ON_FAN",
            "action_key": "fan-01:TURN_ON_FAN",
        }
    ]
    return IntermediateRecommendation(
        recommendation_id=rec_id,
        recommendation_type=rec_type,
        actions=default_actions if actions is None else actions,
        schedule=schedule,
        signal_sources=["TIME_PATTERN", "FREQUENCY"],
        primary_metric_name=metric_name,
        primary_metric_value=score,
        support_count=6,
        signals={"sample": True},
        reason_summary=reason,
    )


class TestResultFormatter:
    def test_1_formats_multiple_valid_recommendations_and_real_engine_output(self) -> None:
        # 1a. Kiểm tra với nhiều đề xuất hợp lệ (cả đơn hành động và kịch bản đa hành động)
        single_rec = _make_intermediate_rec(
            rec_id="time:fan-01:TURN_ON_FAN:13:ALL_DAYS",
            rec_type="TIME_AUTOMATION",
            score=0.92,
            reason="Bật quạt mỗi trưa lúc 13:28.",
            schedule={"hour": 13, "suggested_minute": 28, "suggested_time": "13:28"},
        )
        scenario_rec = _make_intermediate_rec(
            rec_id="scenario:door-01:CLOSE_DOOR+led-01:TURN_ON_LIGHT",
            rec_type="ACTION_SCENARIO",
            actions=[
                {
                    "device_id": "door-01",
                    "intent": "CLOSE_DOOR",
                    "action_key": "door-01:CLOSE_DOOR",
                },
                {
                    "device_id": "led-01",
                    "intent": "TURN_ON_LIGHT",
                    "action_key": "led-01:TURN_ON_LIGHT",
                },
            ],
            score=1.0,
            metric_name="confidence",
            reason="Đóng cửa và bật đèn thường đi cùng nhau buổi tối.",
        )

        engine_result = EngineResult(
            status="READY",
            status_reason=None,
            recommendations=[scenario_rec, single_rec],
        )

        formatter = ResultFormatter()
        formatted = formatter.format(engine_result)

        assert formatted.status == "READY"
        assert formatted.total == 2
        assert formatted.has_recommendations is True
        assert formatted.schema_scope == INTERNAL_FORMATTER_SCHEMA

        first, second = formatted.recommendations
        # Kịch bản đa hành động: device_id/intent cấp ngoài là None, đủ 2 action trong actions
        assert first.rank == 1
        assert first.type == "ACTION_SCENARIO"
        assert first.device_id is None
        assert first.intent is None
        assert len(first.actions) == 2
        assert first.score == 1.0

        # Đề xuất đơn hành động: có trực tiếp device_id và intent
        assert second.rank == 2
        assert second.type == "TIME_AUTOMATION"
        assert second.device_id == "fan-01"
        assert second.intent == "TURN_ON_FAN"
        assert second.score == 0.92

        # 1b. Kiểm tra với đầu ra thực tế từ RecommendationEngine trên CSV mẫu
        sample_csv = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "recommender_samples"
            / "command_history.csv"
        )
        dp = DataProcessor()
        df_clean, txs, _ = dp.process(dp.load_csv(sample_csv))
        real_engine_out = RecommendationEngine().generate(
            FrequencyAnalyzer().analyze(df_clean),
            TimePatternAnalyzer().analyze(df_clean),
            AssociationAnalyzer().analyze(txs),
        )
        real_formatted = formatter.format(real_engine_out)
        assert real_formatted.status == "READY"
        assert real_formatted.total == len(real_engine_out.recommendations) == 10

    def test_2_handles_no_recommendations_from_engine(self) -> None:
        formatter = ResultFormatter()

        insufficient = EngineResult(
            status="INSUFFICIENT_DATA",
            status_reason="Số lệnh hợp lệ (4) chưa đạt ngưỡng tối thiểu (10).",
            recommendations=[],
        )
        res_insuf = formatter.format(insufficient)
        assert res_insuf.status == "INSUFFICIENT_DATA"
        assert res_insuf.status_reason == insufficient.status_reason
        assert res_insuf.recommendations == []
        assert res_insuf.total == 0
        assert res_insuf.has_recommendations is False

        no_patterns = EngineResult(
            status="NO_PATTERNS_FOUND",
            status_reason="Chưa phát hiện mẫu thói quen phù hợp.",
            recommendations=[],
        )
        res_empty_pat = formatter.format(no_patterns)
        assert res_empty_pat.status == "NO_PATTERNS_FOUND"
        assert res_empty_pat.total == 0
        assert res_empty_pat.has_recommendations is False

    def test_3_handles_empty_list_and_none(self) -> None:
        formatter = ResultFormatter()

        res_list = formatter.format([])
        assert res_list.status == "EMPTY"
        assert res_list.recommendations == []
        assert res_list.total == 0
        assert res_list.has_recommendations is False

        res_none = formatter.format(None)
        assert res_none.status == "EMPTY"
        assert res_none.recommendations == []
        assert res_none.total == 0
        assert res_none.has_recommendations is False

    @pytest.mark.parametrize(
        "bad_item",
        [
            # Thiếu device_id
            {"intent": "TURN_ON_FAN", "score": 0.9, "reason": "Test"},
            {"device_id": "", "intent": "TURN_ON_FAN", "score": 0.9, "reason": "Test"},
            {"device_id": "   ", "intent": "TURN_ON_FAN", "score": 0.9, "reason": "Test"},
            {"device_id": None, "intent": "TURN_ON_FAN", "score": 0.9, "reason": "Test"},
            # Thiếu hoặc sai intent
            {"device_id": "fan-01", "score": 0.9, "reason": "Test"},
            {"device_id": "fan-01", "intent": "", "score": 0.9, "reason": "Test"},
            {"device_id": "fan-01", "intent": "   ", "score": 0.9, "reason": "Test"},
            {"device_id": "fan-01", "intent": "INVALID_INTENT", "score": 0.9, "reason": "Test"},
            # Danh sách actions rỗng
            {
                "recommendation_id": "rec-empty-actions",
                "type": "TIME_AUTOMATION",
                "actions": [],
                "score": 0.9,
                "reason": "Test",
            },
        ],
    )
    def test_4_rejects_missing_or_invalid_device_id_and_intent(
        self,
        bad_item: dict[str, object],
    ) -> None:
        formatter = ResultFormatter()
        with pytest.raises(ValueError):
            formatter.format([bad_item])

    @pytest.mark.parametrize(
        ("bad_score", "expected_exc"),
        [
            (-0.01, ValueError),
            (1.01, ValueError),
            (math.nan, ValueError),
            (math.inf, ValueError),
            (-math.inf, ValueError),
            (None, ValueError),
            (True, ValueError),
            ("0.85", TypeError),
        ],
    )
    def test_5_rejects_invalid_scores(
        self,
        bad_score: object,
        expected_exc: type[Exception],
    ) -> None:
        formatter = ResultFormatter()
        item = {
            "device_id": "fan-01",
            "intent": "TURN_ON_FAN",
            "score": bad_score,
            "reason": "Test điểm số không hợp lệ.",
        }
        with pytest.raises(expected_exc):
            formatter.format([item])

    def test_6_preserves_ranking_order_from_engine(self) -> None:
        # Cố ý đặt item có score thấp hơn đứng trước để chứng minh Formatter không tự sắp xếp lại
        rec_first = _make_intermediate_rec(
            rec_id="rec-rank-1",
            score=0.65,
            reason="Đề xuất đứng thứ 1 từ Engine.",
        )
        rec_second = _make_intermediate_rec(
            rec_id="rec-rank-2",
            score=0.98,
            reason="Đề xuất đứng thứ 2 từ Engine.",
        )
        rec_third = _make_intermediate_rec(
            rec_id="rec-rank-3",
            score=0.77,
            reason="Đề xuất đứng thứ 3 từ Engine.",
        )

        engine_out = EngineResult(
            status="READY",
            status_reason=None,
            recommendations=[rec_first, rec_second, rec_third],
        )

        formatted = ResultFormatter().format(engine_out)
        assert [r.recommendation_id for r in formatted.recommendations] == [
            "rec-rank-1",
            "rec-rank-2",
            "rec-rank-3",
        ]
        assert [r.rank for r in formatted.recommendations] == [1, 2, 3]
        assert [r.score for r in formatted.recommendations] == [0.65, 0.98, 0.77]

    def test_7_does_not_mutate_recommendation_content(self) -> None:
        original_schedule = {
            "hour": 22,
            "suggested_minute": 41,
            "suggested_time": "22:41",
            "day_scope": "ALL_DAYS",
        }
        original_reason = "Tắt đèn lúc 22:41 (7/7 ngày qua)."
        original_rec = _make_intermediate_rec(
            rec_id="time:led-01:TURN_OFF_LIGHT:22:ALL_DAYS",
            actions=[
                {
                    "device_id": "led-01",
                    "intent": "TURN_OFF_LIGHT",
                    "action_key": "led-01:TURN_OFF_LIGHT",
                }
            ],
            score=0.9786,
            reason=original_reason,
            schedule=original_schedule,
        )

        formatted = ResultFormatter().format(
            EngineResult(status="READY", status_reason=None, recommendations=[original_rec])
        )
        item = formatted.recommendations[0]

        assert item.device_id == "led-01"
        assert item.intent == "TURN_OFF_LIGHT"
        assert item.score == 0.9786
        assert item.reason == original_reason
        assert item.schedule == original_schedule

        # Thay đổi dict nguồn sau khi format không được làm biến đổi dữ liệu đã format
        original_schedule["hour"] = 99
        assert item.schedule["hour"] == 22