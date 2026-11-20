from __future__ import annotations

from datetime import datetime

from typing import Any

import numpy as np
import pandas as pd

from src.recommender.data_processor import DEFAULT_SUCCESS_STATUSES, AttrDict

REQUIRED_TIME_COLUMNS = {
    "device_id",
    "intent",
    "hour",
    "minute",
    "day_of_week",
    "is_weekend",
    "status",
}

_DOW_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _count_unique_days_by_dow(dates: Any) -> dict[str, int]:
    """Đếm số ngày duy nhất theo từng thứ trong tuần (Mon..Sun)."""
    counts: dict[str, int] = {}
    for d in sorted(set(dates)):
        date_obj = d.date() if hasattr(d, "date") else (
            d if hasattr(d, "weekday") else datetime.fromisoformat(str(d)).date()
        )
        label = _DOW_LABELS[date_obj.weekday()]
        counts[label] = counts.get(label, 0) + 1
    return counts


class TimePatternAnalyzer:
    """Phát hiện thói quen điều khiển thiết bị lặp lại theo khung giờ và nhóm ngày."""

    def __init__(
        self,
        min_consistency: float = 0.6,
        min_occurrences: int = 3,
        min_history_days: int = 3,
        min_weekday_history_days: int = 3,
        min_weekend_history_days: int = 2,
        success_statuses: frozenset[str] | set[str] = DEFAULT_SUCCESS_STATUSES,
    ) -> None:
        if not (0.0 < min_consistency <= 1.0):
            raise ValueError("min_consistency phải nằm trong (0.0, 1.0].")
        if min_occurrences < 2:
            raise ValueError("min_occurrences phải >= 2.")

        self.min_consistency = min_consistency
        self.min_occurrences = min_occurrences
        self.min_history_days = min_history_days
        self.min_weekday_history_days = min_weekday_history_days
        self.min_weekend_history_days = min_weekend_history_days
        self.success_statuses = frozenset(s.strip().upper() for s in success_statuses)

    @staticmethod
    def _validate_input(df: pd.DataFrame) -> str:
        if not isinstance(df, pd.DataFrame):
            raise TypeError(
                "Đầu vào của TimePatternAnalyzer.analyze phải là pandas.DataFrame."
            )

        missing = REQUIRED_TIME_COLUMNS - set(df.columns)
        if missing:
            raise ValueError(
                f"clean_df thiếu các cột bắt buộc (bao gồm 'status'): {sorted(missing)}"
            )

        if "date" in df.columns:
            return "date"
        if "local_date" in df.columns:
            return "local_date"
        raise ValueError("clean_df thiếu cột ngày ('date' hoặc 'local_date').")

    @staticmethod
    def _compute_calendar_denominators(
        df: pd.DataFrame,
        date_col: str,
        observation_days: int | None = None,
    ) -> tuple[int, int, int]:
        min_date = df[date_col].min()
        max_date = df[date_col].max()
        calendar_span = int((max_date - min_date).days) + 1

        all_dates = pd.date_range(min_date, max_date, freq="D")
        span_weekdays = int((all_dates.day_of_week < 5).sum())
        span_weekends = int((all_dates.day_of_week >= 5).sum())

        if observation_days is not None and observation_days > calendar_span:
            total_days = int(observation_days)
            weekday_days = max(span_weekdays, int(round(total_days * 5 / 7)))
            weekend_days = max(span_weekends, total_days - weekday_days)
            return total_days, weekday_days, weekend_days

        return calendar_span, span_weekdays, span_weekends

    def analyze(
        self,
        df: pd.DataFrame | None,
        observation_days: int | None = None,
    ) -> list[AttrDict]:
        if df is None:
            return []

        date_col = self._validate_input(df)
        if df.empty:
            return []

        work_df = df[
            df["status"].astype(str).str.upper().isin(self.success_statuses)
        ].copy()
        if work_df.empty:
            return []

        if "action_key" not in work_df.columns:
            work_df["action_key"] = (
                work_df["device_id"].astype(str) + ":" + work_df["intent"].astype(str)
            )

        total_days, total_weekdays, total_weekends = self._compute_calendar_denominators(
            work_df, date_col=date_col, observation_days=observation_days
        )
        if total_days < self.min_history_days:
            return []

        patterns: list[AttrDict] = []
        grouped = work_df.groupby(
            ["device_id", "intent", "action_key", "hour"], sort=False
        )

        for (device_id, intent, action_key, hour), group in grouped:
            daily_group = group.drop_duplicates(subset=[date_col], keep="first")
            all_occ = len(daily_group)

            candidate_scopes: list[tuple[str, int, int, pd.DataFrame]] = []

            if total_days >= self.min_history_days and all_occ >= self.min_occurrences:
                candidate_scopes.append(("ALL_DAYS", all_occ, total_days, group))

            wd_daily = daily_group[~daily_group["is_weekend"]]
            wd_occ = len(wd_daily)
            if (
                total_weekdays >= self.min_weekday_history_days
                and wd_occ >= self.min_occurrences
            ):
                candidate_scopes.append(
                    ("WEEKDAYS", wd_occ, total_weekdays, group[~group["is_weekend"]])
                )

            we_daily = daily_group[daily_group["is_weekend"]]
            we_occ = len(we_daily)
            if (
                total_weekends >= self.min_weekend_history_days
                and we_occ >= self.min_occurrences
            ):
                candidate_scopes.append(
                    ("WEEKENDS", we_occ, total_weekends, group[group["is_weekend"]])
                )

            best_candidate: AttrDict | None = None
            for scope_name, occ, denom_days, scope_events in candidate_scopes:
                if denom_days <= 0:
                    continue
                consistency = occ / denom_days
                if consistency < self.min_consistency:
                    continue

                pattern_score = round(
                    float(consistency * (1.0 - 0.15 / occ)),
                    4,
                )
                suggested_minute = int(round(float(np.median(scope_events["minute"]))))
                suggested_minute = max(0, min(59, suggested_minute))

                candidate = AttrDict(
                    {
                        "device_id": str(device_id),
                        "intent": str(intent),
                        "action_key": str(action_key),
                        "hour": int(hour),
                        "suggested_minute": suggested_minute,
                        "suggested_time": f"{int(hour):02d}:{suggested_minute:02d}",
                        "day_scope": scope_name,
                        "occurrences": int(occ),
                        "total_days": int(denom_days),
                        "observation_days": int(total_days),
                        "consistency": round(float(consistency), 4),
                        "pattern_score": pattern_score,
                        "active_days_by_dow": _count_unique_days_by_dow(scope_events[date_col])
                    }
                )

                if best_candidate is None or (
                    candidate["pattern_score"],
                    candidate["occurrences"],
                ) > (
                    best_candidate["pattern_score"],
                    best_candidate["occurrences"],
                ):
                    best_candidate = candidate

            if best_candidate is not None:
                patterns.append(best_candidate)

        patterns.sort(
            key=lambda p: (
                -p["pattern_score"],
                -p["occurrences"],
                p["action_key"],
                p["hour"],
            )
        )
        return patterns