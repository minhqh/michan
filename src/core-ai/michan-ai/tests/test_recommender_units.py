from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.recommendation_engine import RecommendationEngine
from src.recommender.result_formatter import ResultFormatter
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer

TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def _make_df(rows: list[dict[str, str]]) -> pd.DataFrame:
    cols = ["cmd_id", "device_id", "intent", "timestamp", "status", "source"]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df


def _run_full_recommender(df: pd.DataFrame):
    dp = DataProcessor()
    df_clean, txs, report = dp.process(df)
    freq = FrequencyAnalyzer().analyze(df_clean)
    patterns = TimePatternAnalyzer().analyze(df_clean)
    rules = AssociationAnalyzer().analyze(txs)
    engine_out = RecommendationEngine().generate(freq, patterns, rules)
    formatted = ResultFormatter().format(engine_out)
    return df_clean, txs, report, freq, patterns, rules, engine_out, formatted


class TestRecommenderUnitsAndEdgeCases:
    def test_01_cold_start_empty_dataframe(self) -> None:
        """Lớp DataProcessor -> ResultFormatter khi hoàn toàn chưa có dữ liệu."""
        df_empty = _make_df([])
        df_clean, txs, report, freq, _, _, _, formatted = _run_full_recommender(df_empty)

        assert df_clean.empty
        assert txs == []
        assert report["valid_rows"] == 0
        assert freq.total_commands == 0
        assert formatted.status == "COLD_START"
        assert formatted.has_recommendations is False
        assert formatted.total == 0
        assert formatted.recommendations == []

    def test_02_insufficient_data_below_minimum_threshold(self) -> None:
        """Ít hơn 10 lệnh hợp lệ -> phải trả về INSUFFICIENT_DATA, không đoán bừa."""
        base = datetime(2026, 11, 2, 7, 0, tzinfo=TZ)
        rows = [
            {
                "cmd_id": f"ins-{i}",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": (base + timedelta(days=i)).isoformat(),
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
            for i in range(6)  # Chỉ 6 lệnh (< 10)
        ]
        _, _, report, _, _, _, _, formatted = _run_full_recommender(_make_df(rows))

        assert report["valid_rows"] == 6
        assert formatted.status == "INSUFFICIENT_DATA"
        assert formatted.has_recommendations is False
        assert formatted.recommendations == []

    def test_03_data_processor_strict_filtering_and_deduplication(self) -> None:
        """DataProcessor chỉ giữ SUCCEEDED từ nguồn người dùng, loại lỗi/tự động/trùng ID."""
        base = datetime(2026, 11, 2, 8, 0, tzinfo=TZ)
        rows = [
            # 2 bản ghi hợp lệ
            {
                "cmd_id": "ok-1",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": base.isoformat(),
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "cmd_id": "ok-2",
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": (base + timedelta(minutes=2)).isoformat(),
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            },
            # Trùng cmd_id với ok-1
            {
                "cmd_id": "ok-1",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": base.isoformat(),
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Các trạng thái không thành công -> phải loại
            {
                "cmd_id": "bad-1",
                "device_id": "fan-01",
                "intent": "TURN_OFF_FAN",
                "timestamp": (base + timedelta(hours=1)).isoformat(),
                "status": "FAILED",
                "source": "VOICE",
            },
            {
                "cmd_id": "bad-2",
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": (base + timedelta(hours=2)).isoformat(),
                "status": "REJECTED",
                "source": "VOICE",
            },
            {
                "cmd_id": "bad-3",
                "device_id": "led-01",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": (base + timedelta(hours=3)).isoformat(),
                "status": "UNKNOWN",
                "source": "APP",
            },
            # Các nguồn sinh tự động -> phải loại để tránh vòng lặp
            {
                "cmd_id": "auto-1",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": (base + timedelta(hours=4)).isoformat(),
                "status": "SUCCEEDED",
                "source": "TEMP_RULE",
            },
            {
                "cmd_id": "auto-2",
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": (base + timedelta(hours=5)).isoformat(),
                "status": "SUCCEEDED",
                "source": "RECOMMENDER",
            },
        ]

        df_clean, txs, report = DataProcessor().process(_make_df(rows))
        assert report["valid_rows"] == 2
        assert report["dropped_duplicates"] == 1
        assert report["dropped_invalid_status"] == 3
        assert report["dropped_automated_source"] == 2
        assert list(df_clean["action_key"]) == [
            "fan-01:TURN_ON_FAN",
            "led-01:TURN_ON_LIGHT",
        ]
        # Hai lệnh cách nhau 2 phút phải được gom thành 1 phiên giao dịch
        assert len(txs) == 1
        assert set(txs[0]) == {"fan-01:TURN_ON_FAN", "led-01:TURN_ON_LIGHT"}

    def test_04_door_recommendation_always_requires_confirmation_and_no_execution_flag(self) -> None:
        """Gợi ý liên quan tới cửa luôn yêu cầu xác nhận và không có trường 'đã thực thi'."""
        base = datetime(2026, 11, 2, 22, 0, tzinfo=TZ)
        rows = [
            {
                "cmd_id": f"door-{d}",
                "device_id": "door-01",
                "intent": "CLOSE_DOOR",
                "timestamp": (base + timedelta(days=d)).isoformat(),
                "status": "SUCCEEDED",
                "source": "APP",
            }
            for d in range(14)
        ]

        _, _, _, _, _, _, engine_out, formatted = _run_full_recommender(_make_df(rows))
        assert formatted.status == "READY"
        assert len(engine_out.recommendations) >= 1

        for raw_rec in engine_out.recommendations:
            if raw_rec.device_id == "door-01":
                assert raw_rec.requires_confirmation is True

        for rec in formatted.recommendations:
            rec_dict = asdict(rec)
            assert "executed" not in rec_dict
            assert "executed_status" not in rec_dict
            assert rec.rank >= 1
            assert 0.0 <= rec.score <= 1.0
            assert "đóng cửa" in rec.reason.lower()

    def test_05_result_formatter_validates_rank_and_preserves_order(self) -> None:
        """ResultFormatter phải chặn rank <= 0 và đánh số thứ tự liên tiếp 1..N."""
        formatter = ResultFormatter()
        with pytest.raises(ValueError):
            formatter.format_item(
                {
                    "recommendation_id": "time:fan-01:TURN_ON_FAN:7:ALL_DAYS",
                    "type": "TIME_AUTOMATION",
                    "actions": [{"device_id": "fan-01", "intent": "TURN_ON_FAN"}],
                    "score": 0.9,
                    "score_metric": "pattern_score",
                    "reason": "Thói quen bật quạt lúc 07:00.",
                },
                rank=0,
            )