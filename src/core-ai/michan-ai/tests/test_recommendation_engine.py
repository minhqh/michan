from __future__ import annotations

import time
import pandas as pd

from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.recommendation_engine import EngineConfig, RecommendationEngine
from src.recommender.result_formatter import ResultFormatter
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer


def _make_freq_summary(total_commands: int = 20, active_days: int = 5) -> dict:
    return {
        "summary": {
            "total_commands": total_commands,
            "active_days": active_days,
        },
        "device_stats": [],
        "intent_stats": [],
        "action_stats": [],
    }


class TestRecommendationEngineAndHardening:
    def test_1_cold_start_and_no_patterns_states(self) -> None:
        engine = RecommendationEngine()

        res_cold = engine.generate(_make_freq_summary(total_commands=8, active_days=4), [], [])
        assert res_cold.status == "INSUFFICIENT_DATA"
        assert res_cold.recommendations == []
        assert res_cold.metadata["valid_command_count"] == 8

        res_empty = engine.generate(_make_freq_summary(total_commands=25, active_days=6), [], [])
        assert res_empty.status == "NO_PATTERNS"
        assert res_empty.recommendations == []

    def test_2_resolves_conflicting_time_automations(self) -> None:
        engine = RecommendationEngine(EngineConfig(conflict_score_margin=0.05))

        # 2a. Một bên trội hơn rõ rệt (0.90 vs 0.65) -> giữ bên mạnh hơn, loại bên yếu
        patterns_dominant = [
            {
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "action_key": "fan-01:TURN_ON_FAN",
                "hour": 21,
                "suggested_minute": 10,
                "suggested_time": "21:10",
                "day_scope": "ALL_DAYS",
                "occurrences": 9,
                "total_days": 10,
                "consistency": 0.9,
                "pattern_score": 0.90,
            },
            {
                "device_id": "fan-01",
                "intent": "TURN_OFF_FAN",
                "action_key": "fan-01:TURN_OFF_FAN",
                "hour": 21,
                "suggested_minute": 40,
                "suggested_time": "21:40",
                "day_scope": "ALL_DAYS",
                "occurrences": 6,
                "total_days": 10,
                "consistency": 0.6,
                "pattern_score": 0.65,
            },
        ]
        res_dom = engine.generate(_make_freq_summary(), patterns_dominant, [])
        assert res_dom.status == "READY"
        assert len(res_dom.recommendations) == 1
        assert res_dom.recommendations[0].actions[0]["intent"] == "TURN_ON_FAN"

        # 2b. Gần ngang điểm (0.80 vs 0.78) -> mâu thuẫn không rõ ràng, loại cả hai
        patterns_ambiguous = [
            dict(patterns_dominant[0], pattern_score=0.80),
            dict(patterns_dominant[1], pattern_score=0.78),
        ]
        res_amb = engine.generate(_make_freq_summary(), patterns_ambiguous, [])
        assert res_amb.status == "NO_PATTERNS"
        assert res_amb.recommendations == []

    def test_3_drops_self_contradictory_scenario_and_merges_symmetric_rules(self) -> None:
        engine = RecommendationEngine()
        rules = [
            # Rule tự mâu thuẫn trên cùng thiết bị -> phải bị loại
            {
                "antecedents": ["fan-01:TURN_ON_FAN"],
                "consequents": ["fan-01:TURN_OFF_FAN"],
                "support": 0.3,
                "confidence": 0.9,
                "lift": 2.0,
                "support_count": 5,
            },
            # Hai chiều đối xứng của cùng cặp thiết bị -> gộp thành 1 scenario
            {
                "antecedents": ["door-01:CLOSE_DOOR"],
                "consequents": ["led-01:TURN_ON_LIGHT"],
                "support": 0.25,
                "confidence": 0.85,
                "lift": 1.8,
                "support_count": 4,
            },
            {
                "antecedents": ["led-01:TURN_ON_LIGHT"],
                "consequents": ["door-01:CLOSE_DOOR"],
                "support": 0.25,
                "confidence": 0.75,
                "lift": 1.8,
                "support_count": 4,
            },
        ]
        res = engine.generate(_make_freq_summary(), [], rules)
        assert res.status == "READY"
        assert len(res.recommendations) == 1
        assert res.recommendations[0].primary_metric_value == 0.85

    def test_4_calendar_span_denominator_prevents_sparse_false_positives(self) -> None:
            # 3 lần bật quạt rải trên khoảng lịch 14 ngày (02/11 T2 -> 06/11 T6 -> 15/11 CN)
            rows = [
                {
                    "command_id": "c1",
                    "device_id": "fan-01",
                    "intent": "TURN_ON_FAN",
                    "timestamp": "2026-11-02T13:00:00+07:00",
                    "status": "SUCCEEDED",
                    "source": "VOICE",
                },
                {
                    "command_id": "c2",
                    "device_id": "fan-01",
                    "intent": "TURN_ON_FAN",
                    "timestamp": "2026-11-06T13:05:00+07:00",
                    "status": "SUCCEEDED",
                    "source": "VOICE",
                },
                {
                    "command_id": "c3",
                    "device_id": "fan-01",
                    "intent": "TURN_ON_FAN",
                    "timestamp": "2026-11-15T13:02:00+07:00",
                    "status": "SUCCEEDED",
                    "source": "VOICE",
                },
            ]
            df_clean, _, stats = DataProcessor().process(pd.DataFrame(rows))
            assert stats["active_days"] == 3
            assert stats["history_span_days"] == 14

            patterns = TimePatternAnalyzer(min_consistency=0.6).analyze(df_clean)
            # consistency = 3/14 (ALL_DAYS), 2/10 (WEEKDAYS), 1/4 (WEEKENDS) -> đều dưới ngưỡng 0.6
            assert patterns == []

    def test_5_id_aware_dedup_and_automated_source_filtering(self) -> None:
        rows = [
            # Hai lệnh khác command_id nhưng cùng giây -> đều phải được giữ lại
            {
                "command_id": "cmd-001",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T08:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            {
                "command_id": "cmd-002",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T08:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Bản ghi trùng lặp exact command_id -> bị loại
            {
                "command_id": "cmd-002",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T08:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "VOICE",
            },
            # Lệnh sinh tự động từ TEMP_RULE -> bị loại
            {
                "command_id": "cmd-003",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": "2026-11-10T09:00:00+07:00",
                "status": "SUCCEEDED",
                "source": "TEMP_RULE",
            },
        ]
        df_clean, _, stats = DataProcessor().process(pd.DataFrame(rows))
        assert len(df_clean) == 2
        assert stats["dropped_duplicates"] == 1
        assert stats["dropped_automated_source"] == 1

    def test_6_large_history_scale_benchmark(self) -> None:
        # Tạo 1.500 dòng lịch sử trên 30 ngày liên tiếp
        records = []
        for day in range(1, 31):
            base_day = f"2026-10-{day:02d}"
            daily_events = [
                ("07:15:00", "led-01", "TURN_ON_LIGHT"),
                ("07:16:00", "door-01", "OPEN_DOOR"),
                ("12:30:00", "fan-01", "TURN_ON_FAN"),
                ("14:00:00", "fan-01", "TURN_OFF_FAN"),
                ("22:30:00", "door-01", "CLOSE_DOOR"),
                ("22:31:00", "led-01", "TURN_OFF_LIGHT"),
            ]
            # 50 bản ghi/ngày x 30 ngày = 1.500 dòng
            for seq in range(50):
                hhmmss, dev, intent = daily_events[seq % len(daily_events)]
                records.append(
                    {
                        "command_id": f"bulk-{day:02d}-{seq:03d}",
                        "device_id": dev,
                        "intent": intent,
                        "timestamp": f"{base_day}T{hhmmss}+07:00",
                        "status": "SUCCEEDED",
                        "source": "APP",
                    }
                )

        raw_df = pd.DataFrame(records)
        start = time.perf_counter()
        df_clean, txs, _ = DataProcessor().process(raw_df)
        freq = FrequencyAnalyzer().analyze(df_clean)
        patterns = TimePatternAnalyzer().analyze(df_clean)
        rules = AssociationAnalyzer().analyze(txs)
        engine_out = RecommendationEngine().generate(freq, patterns, rules)
        formatted = ResultFormatter().format(engine_out)
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        assert formatted.status == "READY"
        assert formatted.total > 0
        assert formatted.metadata["valid_command_count"] == 1500
        assert elapsed_ms < 500.0