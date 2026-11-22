from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pandas as pd

REQUIRED_ANALYZER_COLUMNS: frozenset[str] = frozenset(
    {"device_id", "intent", "status", "action_key", "date"}
)


@dataclass(frozen=True)
class ActionFrequencyStat:
    """Thống kê tần suất sử dụng của một cặp (device_id, intent)."""

    device_id: str
    intent: str
    action_key: str
    count: int
    total_commands: int
    global_share: float
    device_share: float
    active_days: int
    total_days: int
    active_day_ratio: float
    avg_commands_per_day: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FrequencySummary:
    """Báo cáo tổng hợp phân tích tần suất và đánh giá mức độ đủ dữ liệu."""

    total_commands: int
    total_days: int
    is_sufficient: bool
    insufficient_reason: str | None
    device_counts: dict[str, int]
    intent_counts: dict[str, int]
    frequent_devices: list[str]
    action_stats: list[ActionFrequencyStat]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_commands": self.total_commands,
            "total_days": self.total_days,
            "is_sufficient": self.is_sufficient,
            "insufficient_reason": self.insufficient_reason,
            "device_counts": self.device_counts,
            "intent_counts": self.intent_counts,
            "frequent_devices": self.frequent_devices,
            "action_stats": [item.to_dict() for item in self.action_stats],
        }


class FrequencyAnalyzer:
    """
    Phân tích tần suất sử dụng theo thiết bị, theo intent và theo cặp (device_id, intent).
    Đầu vào bắt buộc là DataFrame đã làm sạch từ DataProcessor (chỉ gồm lệnh SUCCEEDED).
    """

    def __init__(
        self,
        min_total_commands: int = 10,
        min_active_days: int = 3,
        min_device_share: float = 0.2,
    ) -> None:
        if min_total_commands <= 0 or min_active_days <= 0:
            raise ValueError("min_total_commands và min_active_days phải lớn hơn 0.")
        if not (0.0 < min_device_share <= 1.0):
            raise ValueError("min_device_share phải nằm trong khoảng (0, 1].")

        self.min_total_commands = min_total_commands
        self.min_active_days = min_active_days
        self.min_device_share = min_device_share

    def _validate_input(self, clean_df: pd.DataFrame) -> None:
            if not isinstance(clean_df, pd.DataFrame):
                raise TypeError("Đầu vào của FrequencyAnalyzer.analyze phải là pandas.DataFrame.")

            missing_cols = REQUIRED_ANALYZER_COLUMNS - set(clean_df.columns)
            if missing_cols:
                raise ValueError(
                    f"clean_df thiếu các cột bắt buộc để phân tích tần suất: {sorted(missing_cols)}"
                )

            if not clean_df.empty:
                non_succeeded = clean_df["status"].astype(str).str.upper() != "SUCCEEDED"
                if non_succeeded.any():
                    raise ValueError(
                        "Phát hiện bản ghi có status khác 'SUCCEEDED'. "
                        "Hãy chạy qua DataProcessor.clean_dataframe() trước khi phân tích."
                    )

    def analyze(self, clean_df: pd.DataFrame | None) -> FrequencySummary:
        if clean_df is None:
            return FrequencySummary(
                total_commands=0,
                total_days=0,
                is_sufficient=False,
                insufficient_reason="Không có dữ liệu lịch sử (None).",
                device_counts={},
                intent_counts={},
                frequent_devices=[],
                action_stats=[],
            )

        self._validate_input(clean_df)

        if clean_df.empty:
            return FrequencySummary(
                total_commands=0,
                total_days=0,
                is_sufficient=False,
                insufficient_reason="Không có bản ghi lệnh hợp lệ trong lịch sử.",
                device_counts={},
                intent_counts={},
                frequent_devices=[],
                action_stats=[],
            )

        total_commands = int(len(clean_df))
        total_days = int(clean_df["date"].nunique())

        is_sufficient = True
        insufficient_reason: str | None = None
        if total_commands < self.min_total_commands:
            is_sufficient = False
            insufficient_reason = (
                f"Số lệnh hợp lệ ({total_commands}) chưa đạt ngưỡng tối thiểu "
                f"({self.min_total_commands})."
            )
        elif total_days < self.min_active_days:
            is_sufficient = False
            insufficient_reason = (
                f"Số ngày có dữ liệu ({total_days}) chưa đạt ngưỡng tối thiểu "
                f"({self.min_active_days} ngày)."
            )

        # 1. Thống kê số lần sử dụng theo từng thiết bị
        device_series = clean_df["device_id"].value_counts()
        device_counts: dict[str, int] = {
            str(dev): int(cnt) for dev, cnt in device_series.items()
        }

        # 2. Thống kê tổng hợp theo từng intent trên mọi thiết bị
        intent_series = clean_df["intent"].value_counts()
        intent_counts: dict[str, int] = {
            str(intent): int(cnt) for intent, cnt in intent_series.items()
        }

        # 3. Xác định nhóm thiết bị được sử dụng thường xuyên
        frequent_devices = [
            dev
            for dev, cnt in device_counts.items()
            if (cnt / total_commands) >= self.min_device_share
        ]

        # 4. Thống kê chi tiết từng cặp (device_id, intent)
        grouped = (
            clean_df.groupby(["device_id", "intent", "action_key"], as_index=False)
            .agg(
                count=("action_key", "count"),
                active_days=("date", "nunique"),
            )
            .sort_values(
                by=["count", "active_days", "action_key"],
                ascending=[False, False, True],
            )
        )

        stats: list[ActionFrequencyStat] = []
        for row in grouped.itertuples(index=False):
            dev_id = str(row.device_id)
            cnt = int(row.count)
            act_days = int(row.active_days)
            dev_total = device_counts.get(dev_id, cnt)

            stats.append(
                ActionFrequencyStat(
                    device_id=dev_id,
                    intent=str(row.intent),
                    action_key=str(row.action_key),
                    count=cnt,
                    total_commands=total_commands,
                    global_share=round(cnt / total_commands, 4),
                    device_share=round(cnt / dev_total, 4) if dev_total > 0 else 0.0,
                    active_days=act_days,
                    total_days=total_days,
                    active_day_ratio=round(act_days / total_days, 4)
                    if total_days > 0
                    else 0.0,
                    avg_commands_per_day=round(cnt / total_days, 4)
                    if total_days > 0
                    else 0.0,
                )
            )

        return FrequencySummary(
            total_commands=total_commands,
            total_days=total_days,
            is_sufficient=is_sufficient,
            insufficient_reason=insufficient_reason,
            device_counts=device_counts,
            intent_counts=intent_counts,
            frequent_devices=frequent_devices,
            action_stats=stats,
        )

    def get_frequent_actions(
        self,
        summary: FrequencySummary,
        min_count: int = 3,
        min_active_day_ratio: float = 0.4,
    ) -> list[ActionFrequencyStat]:
        """Lọc danh sách các hành động xuất hiện thường xuyên theo số lần và tỷ lệ ngày."""
        if not summary.is_sufficient:
            return []
        return [
            item
            for item in summary.action_stats
            if item.count >= min_count and item.active_day_ratio >= min_active_day_ratio
        ]


if __name__ == "__main__":
    from src.recommender.data_processor import DataProcessor

    sample_csv = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "recommender_samples"
        / "command_history.csv"
    )
    dp = DataProcessor()
    df_clean, _, _ = dp.process(dp.load_csv(sample_csv))

    analyzer = FrequencyAnalyzer()
    result = analyzer.analyze(df_clean)

    print("=== KẾT QUẢ PHÂN TÍCH TẦN SUẤT ===")
    print(
        f"- Đủ dữ liệu đề xuất: {result.is_sufficient} "
        f"({result.total_commands} lệnh / {result.total_days} ngày)"
    )
    print(f"- Số lần dùng theo thiết bị: {result.device_counts}")
    print(f"- Số lần dùng theo intent:   {result.intent_counts}")
    print(f"- Thiết bị dùng thường xuyên: {result.frequent_devices}")
    print("- Chi tiết từng cặp (device_id, intent):")
    for stat in result.action_stats:
        print(
            f"  * {stat.action_key:<24} | count={stat.count:2d} | "
            f"active_day_ratio={stat.active_day_ratio:.2f} | "
            f"avg_per_day={stat.avg_commands_per_day:.2f}"
        )