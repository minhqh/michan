from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.generate_recommender_data import OUTPUT_DIR, generate_all
from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.recommendation_engine import RecommendationEngine
from src.recommender.result_formatter import FormattedRecommendationResult, ResultFormatter
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer


def _ensure_datasets() -> dict[str, Any]:
    exp_file = OUTPUT_DIR / "expectations.json"
    if not exp_file.exists():
        return generate_all()
    return json.loads(exp_file.read_text(encoding="utf-8"))


def _run_pipeline_on_csv(
    csv_path: Path,
) -> tuple[Any, dict[str, Any], list[dict[str, Any]], list[Any], FormattedRecommendationResult]:
    dp = DataProcessor()
    raw_df = dp.load_csv(csv_path)
    df_clean, txs, report = dp.process(raw_df)
    freq = FrequencyAnalyzer().analyze(df_clean)
    patterns = TimePatternAnalyzer().analyze(df_clean)
    rules = AssociationAnalyzer().analyze(txs)
    engine_out = RecommendationEngine().generate(freq, patterns, rules)
    formatted = ResultFormatter().format(engine_out)
    return freq, report, patterns, rules, formatted


class TestRecommenderSimulatedDatasets:
    def test_dataset_01_stable_detects_all_daily_routines(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_01_stable.csv"]

        _, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_01_stable.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert formatted.status == exp["expected_status"]
        assert formatted.has_recommendations is True

        detected = {
            (r.device_id, r.intent, r.schedule["hour"], r.schedule["day_scope"])
            for r in formatted.recommendations
            if r.type == "TIME_AUTOMATION" and r.schedule is not None
        }
        for item in exp["expected_time_automations"]:
            key = (item["device_id"], item["intent"], item["hour"], item["day_scope"])
            assert key in detected

    def test_dataset_02_noisy_filters_errors_and_keeps_core_habits(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_02_noisy.csv"]

        freq, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_02_noisy.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert report["dropped_invalid_status"] == exp["expected_dropped_invalid_status"]
        assert report["dropped_automated_source"] == exp["expected_dropped_automated_source"]
        assert report["dropped_duplicates"] == exp["expected_dropped_duplicates"]
        assert freq.total_commands == exp["expected_valid_commands"]
        assert formatted.status == exp["expected_status"]

        detected = {
            (r.device_id, r.intent, r.schedule["hour"])
            for r in formatted.recommendations
            if r.type == "TIME_AUTOMATION" and r.schedule is not None
        }
        for item in exp["expected_time_automations"]:
            assert (item["device_id"], item["intent"], item["hour"]) in detected

    def test_dataset_03_variable_separates_weekdays_and_weekends(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_03_variable.csv"]

        _, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_03_variable.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert formatted.status == exp["expected_status"]

        detected_scoped = {
            (r.device_id, r.intent, r.schedule["hour"], r.schedule["day_scope"])
            for r in formatted.recommendations
            if r.type == "TIME_AUTOMATION" and r.schedule is not None
        }
        for item in exp["expected_scoped_patterns"]:
            key = (item["device_id"], item["intent"], item["hour"], item["day_scope"])
            assert key in detected_scoped

    def test_dataset_04_association_discovers_co_occurring_scenarios(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_04_association.csv"]

        _, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_04_association.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert formatted.status == exp["expected_status"]

        time_recs = [r for r in formatted.recommendations if r.type == "TIME_AUTOMATION"]
        assert len(time_recs) == exp["expected_time_automation_count"]

        scenario_sets = [
            frozenset(a.action_key for a in r.actions)
            for r in formatted.recommendations
            if r.type == "ACTION_SCENARIO"
        ]
        for expected_pair in exp["expected_scenarios"]:
            assert frozenset(expected_pair) in scenario_sets

    def test_dataset_05_frequency_captures_skewed_device_usage(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_05_frequency.csv"]

        freq, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_05_frequency.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert freq.device_counts == exp["expected_device_counts"]

        top_device = max(freq.device_counts.items(), key=lambda kv: kv[1])[0]
        assert top_device == exp["expected_top_device"]

        recommended_devices = {
            a.device_id for r in formatted.recommendations for a in r.actions
        }
        for forbidden_dev in exp["forbidden_automation_devices"]:
            assert forbidden_dev not in recommended_devices

    def test_dataset_06_random_produces_no_false_recommendations(self) -> None:
        expectations = _ensure_datasets()
        exp = expectations["dataset_06_random.csv"]

        _, report, _, _, formatted = _run_pipeline_on_csv(OUTPUT_DIR / "dataset_06_random.csv")
        assert report["valid_rows"] == exp["expected_valid_commands"]
        assert formatted.status == exp["expected_status"]
        assert formatted.total == exp["expected_total_recommendations"]
        assert formatted.has_recommendations is False
        assert formatted.recommendations == []