from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer


class TestDataProcessor:
    def test_filters_status_intent_source_and_missing(self) -> None:
        raw_rows = [
            # Hợp lệ
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T13:20:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Loại do status != SUCCEEDED (kể cả SUCCESS cũ, FAILED, REJECTED, UNKNOWN)
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T13:25:00+07:00",
                "status": "SUCCESS",
                "source": "VOICE",
            },
            {
                "device_id": "fan-01",
                "intent": "TURN_OFF_FAN",
                "timestamp": "2026-11-10T14:00:00+07:00",
                "status": "FAILED",
                "source": "VOICE",
            },
            {
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": "2026-11-10T15:00:00+07:00",
                "status": "REJECTED",
                "source": "VOICE",
            },
            # Loại do intent không phải điều khiển thiết bị
            {
                "device_id": "sensor-01",
                "intent": "GET_ENV_STATUS",
                "timestamp": "2026-11-10T16:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Loại do nguồn tự động RECOMMENDER & TEMP_RULE
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-10T18:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "RECOMMENDER",
            },
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T18:05:00+07:00",
                "status": "SUCCEEDED",
                "source": "TEMP_RULE",
            },
            # Loại do thiếu device_id
            {
                "device_id": "",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": "2026-11-10T22:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
        ]

        dp = DataProcessor()
        clean_df, report = dp.clean_dataframe(raw_rows)

        assert report.raw_rows == 8
        assert report.dropped_missing_fields == 1
        assert report.dropped_failed_status == 3
        assert report.dropped_invalid_intent == 1
        assert report.dropped_excluded_source == 2
        assert report.clean_rows == 1
        assert clean_df.iloc[0]["action_key"] == "fan-01:TURN_ON_FAN"

    def test_timezone_conversion_and_naive_rejection(self) -> None:
        raw_rows = [
            # UTC 00:05Z -> 07:05+07:00
            {
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": "2026-11-16T00:05:00Z",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Naive timestamp (thiếu múi giờ) -> bị loại mặc định
            {
                "device_id": "led-01",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": "2026-11-16T07:10:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
        ]

        strict_dp = DataProcessor(assume_naive_timezone=False)
        clean_strict, report_strict = strict_dp.clean_dataframe(raw_rows)
        assert report_strict.dropped_invalid_timestamp == 1
        assert len(clean_strict) == 1
        assert int(clean_strict.iloc[0]["hour"]) == 7

        lenient_dp = DataProcessor(assume_naive_timezone=True)
        clean_lenient, report_lenient = lenient_dp.clean_dataframe(raw_rows)
        assert report_lenient.dropped_invalid_timestamp == 0
        assert len(clean_lenient) == 2

    def test_deduplication_by_cmd_id_and_composite_fallback(self) -> None:
        # 1. Có cmd_id -> khử trùng theo cmd_id
        rows_with_id = [
            {
                "cmd_id": "cmd-101",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T13:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "cmd_id": "cmd-101",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T13:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
        ]
        dp = DataProcessor()
        clean_id, rep_id = dp.clean_dataframe(rows_with_id)
        assert rep_id.dropped_duplicates == 1
        assert len(clean_id) == 1

        # 2. Không có cmd_id -> khử trùng theo (device_id, intent, timestamp, source)
        rows_no_id = [
            {
                "device_id": "led-01",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": "2026-11-10T22:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            },
            {
                "device_id": "led-01",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": "2026-11-10T22:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            },
        ]
        clean_no_id, rep_no_id = dp.clean_dataframe(rows_no_id)
        assert rep_no_id.dropped_duplicates == 1
        assert len(clean_no_id) == 1

    def test_build_transactions_prevents_chaining_and_midnight_cross(self) -> None:
        raw_rows = [
            # Chuỗi 0p -> 9p -> 18p: 18p vượt trần 15p phải tách phiên
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T10:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-10T10:09:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "device_id": "door-01",
                "intent": "CLOSE_DOOR",
                "timestamp": "2026-11-10T10:18:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Xuyên qua nửa đêm (23:56 -> 00:02 ngày hôm sau): phải tách ngày
            {
                "device_id": "led-01",
                "intent": "TURN_OFF_LIGHT",
                "timestamp": "2026-11-10T23:56:00+07:00",
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            },
            {
                "device_id": "door-01",
                "intent": "CLOSE_DOOR",
                "timestamp": "2026-11-11T00:02:00+07:00",
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            },
        ]

        dp = DataProcessor(
            transaction_window_minutes=10,
            max_session_duration_minutes=15,
        )
        _, txs, report = dp.process(raw_rows)

        assert report.transaction_count == 4
        assert txs == [
            ["fan-01:TURN_ON_FAN", "led-01:TURN_ON_LIGHT"],
            ["door-01:CLOSE_DOOR"],
            ["led-01:TURN_OFF_LIGHT"],
            ["door-01:CLOSE_DOOR"],
        ]

    def test_missing_required_column_raises_error(self) -> None:
        dp = DataProcessor()
        bad_df = pd.DataFrame([{"device_id": "fan-01", "intent": "TURN_ON_FAN"}])
        with pytest.raises(ValueError, match="thiếu các cột bắt buộc"):
            dp.clean_dataframe(bad_df)


class TestFrequencyAnalyzer:
    def test_metrics_semantics_and_sufficiency(self) -> None:
        sample_csv = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "recommender_samples"
            / "command_history.csv"
        )
        dp = DataProcessor()
        clean_df, _, _ = dp.process(dp.load_csv(sample_csv))

        summary = FrequencyAnalyzer().analyze(clean_df)
        assert summary.is_sufficient is True
        assert summary.total_commands == 45
        assert summary.total_days == 7
        assert summary.intent_counts["TURN_OFF_LIGHT"] == 12

        top_stat = summary.action_stats[0]
        assert top_stat.action_key == "led-01:TURN_OFF_LIGHT"
        assert top_stat.count == 12
        assert top_stat.active_day_ratio == 1.0
        assert top_stat.avg_commands_per_day == round(12 / 7, 4)

    def test_insufficient_data_returns_false(self) -> None:
        rows = [
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T13:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
        ]
        dp = DataProcessor()
        clean_df, _ = dp.clean_dataframe(rows)

        analyzer = FrequencyAnalyzer(min_total_commands=10, min_active_days=3)
        summary = analyzer.analyze(clean_df)
        assert summary.is_sufficient is False
        assert analyzer.get_frequent_actions(summary) == []

    def test_rejects_missing_or_failed_status(self) -> None:
        analyzer = FrequencyAnalyzer()
        no_status_df = pd.DataFrame(
            [
                {
                    "device_id": "fan-01",
                    "intent": "TURN_ON_FAN",
                    "action_key": "fan-01:TURN_ON_FAN",
                    "date": "2026-11-10",
                }
            ]
        )
        with pytest.raises(ValueError, match="status"):
            analyzer.analyze(no_status_df)

        failed_df = no_status_df.assign(status="FAILED")
        with pytest.raises(ValueError, match="SUCCEEDED"):
            analyzer.analyze(failed_df)


class TestTimePatternAnalyzer:
    def test_weekday_scoped_pattern_and_unique_dow_count(self) -> None:
        # Tạo 5 ngày thường (T2-T6) + 2 ngày cuối tuần (T7-CN)
        # Chỉ bật đèn lúc 07:10-07:20 vào 4/5 ngày thường (T2 bấm 2 lần trong cùng giờ)
        rows = [
            # Thứ 2 (2026-11-09) - bấm 2 lần trong khung 07h
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-09T07:10:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-09T07:20:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Thứ 3 (2026-11-10)
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-10T07:12:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Thứ 4 (2026-11-11)
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-11T07:14:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Thứ 5 (2026-11-12)
            {
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": "2026-11-12T07:16:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Thứ 6, Thứ 7, CN hoạt động khung giờ khác để đủ ngày lịch sử
            {
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": "2026-11-13T18:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": "2026-11-14T18:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": "2026-11-15T18:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
        ]

        dp = DataProcessor()
        clean_df, _ = dp.clean_dataframe(rows)
        patterns = TimePatternAnalyzer(min_consistency=0.75, min_occurrences=3).analyze(
            clean_df
        )

        assert len(patterns) == 1
        p = patterns[0]
        assert p.day_scope == "WEEKDAYS"
        assert p.occurrences == 4
        assert p.total_days == 5
        assert p.day_consistency == 0.8
        # Thứ 2 bấm 2 lần nhưng số ngày duy nhất của Mon phải là 1
        assert p.active_days_by_dow == {"Mon": 1, "Tue": 1, "Wed": 1, "Thu": 1}

    def test_rejects_missing_status(self) -> None:
        analyzer = TimePatternAnalyzer()
        bad_df = pd.DataFrame(
            [
                {
                    "device_id": "fan-01",
                    "intent": "TURN_ON_FAN",
                    "action_key": "fan-01:TURN_ON_FAN",
                    "date": "2026-11-10",
                    "hour": 13,
                    "minute": 30,
                    "day_of_week": 1,
                    "is_weekend": False,
                }
            ]
        )
        with pytest.raises(ValueError, match="status"):
            analyzer.analyze(bad_df)


class TestAssociationAnalyzer:
    def test_apriori_metrics_and_colon_in_device_id(self) -> None:
        txs = [
            ["room1:led-01:TURN_ON_LIGHT", "room1:door-01:CLOSE_DOOR"],
            ["room1:led-01:TURN_ON_LIGHT", "room1:door-01:CLOSE_DOOR"],
            ["room1:led-01:TURN_ON_LIGHT", "room1:door-01:CLOSE_DOOR"],
            ["room1:fan-01:TURN_ON_FAN"],
        ]

        rules = AssociationAnalyzer(
            min_support=0.5,
            min_confidence=0.8,
            min_lift=1.1,
            min_support_count=3,
        ).analyze(txs)

        assert len(rules) == 2
        r0 = rules[0]
        assert r0.consequent_device_id in {"room1:led-01", "room1:door-01"}
        assert r0.support == 0.75
        assert r0.confidence == 1.0
        assert r0.lift == round(1.0 / 0.75, 4)

    def test_exclude_same_device_configuration(self) -> None:
            txs = [
                ["fan-01:TURN_ON_FAN", "fan-01:TURN_OFF_FAN"],
                ["fan-01:TURN_ON_FAN", "fan-01:TURN_OFF_FAN"],
                ["fan-01:TURN_ON_FAN", "fan-01:TURN_OFF_FAN"],
                ["led-01:TURN_ON_LIGHT"],
            ]

            strict_rules = AssociationAnalyzer(exclude_same_device=True).analyze(txs)
            assert strict_rules == []

            relaxed_rules = AssociationAnalyzer(exclude_same_device=False).analyze(txs)
            assert len(relaxed_rules) == 2

    def test_invalid_transactions_type_raises_type_error(self) -> None:
        analyzer = AssociationAnalyzer()
        with pytest.raises(TypeError):
            analyzer.analyze("fan-01:TURN_ON_FAN")  # type: ignore[arg-type]