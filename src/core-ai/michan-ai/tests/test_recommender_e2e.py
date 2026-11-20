from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.recommender.association_analyzer import AssociationAnalyzer
from src.recommender.data_processor import DataProcessor, VALID_CONTROL_INTENTS
from src.recommender.frequency_analyzer import FrequencyAnalyzer
from src.recommender.recommendation_engine import RecommendationEngine
from src.recommender.result_formatter import (
    INTERNAL_FORMATTER_SCHEMA,
    FormattedRecommendationResult,
    ResultFormatter,
)
from src.recommender.time_pattern_analyzer import TimePatternAnalyzer

SAMPLE_CSV_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "recommender_samples"
    / "command_history.csv"
)


def _run_full_recommender_pipeline(raw_df: pd.DataFrame) -> FormattedRecommendationResult:
    """Chạy trọn luồng từ dữ liệu thô qua 6 module của Recommender."""
    processor = DataProcessor()
    df_clean, transactions, _ = processor.process(raw_df)

    freq_results = FrequencyAnalyzer().analyze(df_clean)
    time_patterns = TimePatternAnalyzer().analyze(df_clean)
    assoc_rules = AssociationAnalyzer().analyze(transactions)

    engine_result = RecommendationEngine().generate(
        freq_results,
        time_patterns,
        assoc_rules,
    )
    return ResultFormatter().format(engine_result)


class TestRecommenderEndToEnd:
    def test_1_e2e_happy_path_from_csv_to_formatted_output(self) -> None:
        """Luồng chuẩn E2E: đọc CSV mẫu -> phân tích -> hợp nhất -> chuẩn hóa đầu ra."""
        raw_df = DataProcessor().load_csv(SAMPLE_CSV_PATH)
        formatted = _run_full_recommender_pipeline(raw_df)

        assert formatted.status == "READY"
        assert formatted.status_reason is None
        assert formatted.has_recommendations is True
        assert formatted.total == len(formatted.recommendations) > 0
        assert formatted.schema_scope == INTERNAL_FORMATTER_SCHEMA

        rec_types = {item.type for item in formatted.recommendations}
        assert "TIME_AUTOMATION" in rec_types
        assert "ACTION_SCENARIO" in rec_types

        # Kiểm tra thứ tự rank liên tục 1..N và không trùng recommendation_id
        ranks = [item.rank for item in formatted.recommendations]
        assert ranks == list(range(1, formatted.total + 1))

        rec_ids = [item.recommendation_id for item in formatted.recommendations]
        assert len(rec_ids) == len(set(rec_ids))

        # Kiểm tra tính hợp lệ của từng đề xuất và khả năng serialize JSON thuần
        for item in formatted.recommendations:
            assert math.isfinite(item.score)
            assert 0.0 <= item.score <= 1.0
            assert item.reason.strip() != ""
            assert len(item.actions) >= 1
            for action in item.actions:
                assert action.device_id.strip() != ""
                assert action.intent in VALID_CONTROL_INTENTS

        serialized = json.dumps(formatted.to_dict(), ensure_ascii=False)
        assert isinstance(serialized, str) and len(serialized) > 0

    def test_2_e2e_cold_start_and_insufficient_data(self) -> None:
        """Cold-start: lịch sử rỗng hoặc dưới ngưỡng tối thiểu (< 10 lệnh hợp lệ)."""
        raw_df = DataProcessor().load_csv(SAMPLE_CSV_PATH)

        # 2a. Bảng dữ liệu rỗng hoàn toàn
        empty_df = raw_df.iloc[0:0].copy()
        res_empty = _run_full_recommender_pipeline(empty_df)
        assert res_empty.status == "COLD_START"
        assert res_empty.recommendations == []
        assert res_empty.total == 0
        assert res_empty.has_recommendations is False
        assert res_empty.status_reason is not None and res_empty.status_reason.strip() != ""

        # 2b. Lịch sử mới có 5 lệnh (chưa đủ ngưỡng tối thiểu 10 lệnh)
        small_df = raw_df.head(5).copy()
        res_small = _run_full_recommender_pipeline(small_df)
        assert res_small.status == "INSUFFICIENT_DATA"
        assert res_small.recommendations == []
        assert res_small.total == 0
        assert res_small.has_recommendations is False

    def test_3_e2e_noisy_and_non_patterned_data_produces_no_hallucinations(self) -> None:
            """Dữ liệu nhiễu / toàn lệnh lỗi / thao tác rời rạc không lặp lại."""
            raw_df = DataProcessor().load_csv(SAMPLE_CSV_PATH)

            # 3a. Toàn bộ log là UNKNOWN hoặc trạng thái lỗi (FAILED / REJECTED)
            noisy_df = raw_df.copy()
            if "intent" in noisy_df.columns:
                noisy_df["intent"] = "UNKNOWN"
            for status_col in ("status", "executed_status", "execution_status"):
                if status_col in noisy_df.columns:
                    noisy_df[status_col] = "FAILED"

            res_noisy = _run_full_recommender_pipeline(noisy_df)
            assert res_noisy.status == "COLD_START"
            assert res_noisy.total == 0
            assert res_noisy.has_recommendations is False

            # 3b. Đủ số lượng lệnh hợp lệ (12 lệnh) nhưng phân tán rời rạc trên 12 ngày/giờ khác nhau
            scattered_rows: list[dict[str, Any]] = []
            base_template = raw_df.iloc[0].to_dict()
            sample_pairs = [
                ("fan-01", "TURN_ON_FAN"),
                ("fan-01", "TURN_OFF_FAN"),
                ("led-01", "TURN_ON_LIGHT"),
                ("led-01", "TURN_OFF_LIGHT"),
                ("door-01", "OPEN_DOOR"),
                ("door-01", "CLOSE_DOOR"),
            ]
            time_cols = [
                col
                for col in raw_df.columns
                if any(token in col.lower() for token in ("time", "date", "_at"))
            ]
            record_id_cols = [
                col
                for col in raw_df.columns
                if col.lower() in {"id", "cmd_id", "command_id", "log_id", "request_id", "client_request_id"}
            ]

            for idx in range(12):
                row = dict(base_template)
                dev_id, intent = sample_pairs[idx % len(sample_pairs)]
                if "device_id" in row:
                    row["device_id"] = dev_id
                if "intent" in row:
                    row["intent"] = intent
                for id_col in record_id_cols:
                    row[id_col] = f"scattered-cmd-{idx + 1:03d}"

                ts_str = f"2026-11-{idx + 1:02d}T{idx:02d}:{(idx * 7) % 60:02d}:00+07:00"
                for ts_col in time_cols:
                    row[ts_col] = ts_str

                for status_col in ("status", "executed_status", "execution_status"):
                    if status_col in row:
                        row[status_col] = "SUCCEEDED"
                scattered_rows.append(row)

            scattered_df = pd.DataFrame(scattered_rows)
            df_clean, _, _ = DataProcessor().process(scattered_df)
            assert len(df_clean) == 12

            res_scattered = _run_full_recommender_pipeline(scattered_df)
            assert res_scattered.status == "NO_PATTERNS"
            assert res_scattered.recommendations == []
            assert res_scattered.total == 0
            assert res_scattered.has_recommendations is False

    def test_4_e2e_safety_boundaries_no_execution_flags(self) -> None:
        """Ranh giới an toàn: Recommender chỉ xuất gợi ý, không tự thực thi thiết bị."""
        raw_df = DataProcessor().load_csv(SAMPLE_CSV_PATH)
        formatted = _run_full_recommender_pipeline(raw_df)
        payload = formatted.to_dict()

        forbidden_exec_keys = {
            "executed_status",
            "auto_executed",
            "gateway_ack",
            "command_id",
        }
        assert forbidden_exec_keys.isdisjoint(payload.keys())

        for rec in payload["recommendations"]:
            assert forbidden_exec_keys.isdisjoint(rec.keys())
            assert rec["type"] in {"TIME_AUTOMATION", "ACTION_SCENARIO"}
            assert isinstance(rec["reason"], str) and len(rec["reason"]) > 0

    def test_5_e2e_determinism_and_latency_benchmark(self) -> None:
        """Tính tất định 100% và đo độ trễ toàn luồng E2E."""
        raw_df = DataProcessor().load_csv(SAMPLE_CSV_PATH)

        outputs: list[dict[str, Any]] = []
        latencies_ms: list[float] = []

        for _ in range(10):
            start = time.perf_counter()
            res = _run_full_recommender_pipeline(raw_df)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            latencies_ms.append(elapsed_ms)
            outputs.append(res.to_dict())

        # Mọi lần chạy trên cùng dữ liệu phải cho kết quả giống nhau tuyệt đối
        first_output = outputs[0]
        for run_output in outputs[1:]:
            assert run_output == first_output

        p50 = float(np.percentile(latencies_ms, 50))
        p95 = float(np.percentile(latencies_ms, 95))
        print(
            f"\n[Benchmark Recommender E2E] Rows: {len(raw_df)} | "
            f"Recommendations: {first_output['total']} | "
            f"Latency p50: {p50:.2f} ms | p95: {p95:.2f} ms"
        )
        assert p95 < 500.0