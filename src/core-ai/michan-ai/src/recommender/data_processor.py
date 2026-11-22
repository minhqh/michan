from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
DEFAULT_SUCCESS_STATUSES = frozenset({"SUCCEEDED"})
DEFAULT_TRANSACTION_WINDOW_MINUTES = 10
DEFAULT_MAX_SESSION_MINUTES = 15

VALID_CONTROL_INTENTS = frozenset(
    {
        "TURN_ON_FAN",
        "TURN_OFF_FAN",
        "OPEN_DOOR",
        "CLOSE_DOOR",
        "TURN_ON_LIGHT",
        "TURN_OFF_LIGHT",
    }
)

AUTOMATED_SOURCES = frozenset(
    {
        "AUTO",
        "AUTOMATION",
        "TEMP_RULE",
        "RECOMMENDER",
        "SYSTEM",
        "SYSTEM_RULE",
    }
)

REQUIRED_COLUMNS = {"device_id", "intent", "timestamp", "status"}
CANDIDATE_ID_COLUMNS = ("cmd_id", "command_id", "log_id", "id", "request_id")

_ATTR_ALIASES: dict[str, str] = {
    "clean_rows": "valid_rows",
    "dropped_missing": "dropped_missing_fields",
    "dropped_failed_status": "dropped_invalid_status",
    "dropped_excluded_source": "dropped_automated_source",
    "active_days": "occurrences",
    "day_consistency": "consistency",
}

class AttrDict(dict):
    """Dictionary hỗ trợ truy cập khóa dưới dạng thuộc tính (dot notation)."""

    def __getattr__(self, name: str) -> Any:
        target_key = _ATTR_ALIASES.get(name, name)
        try:
            return self[target_key]
        except KeyError as exc:
            raise AttributeError(
                f"'{type(self).__name__}' object has no attribute '{name}'"
            ) from exc

    def __setattr__(self, name: str, value: Any) -> None:
        target_key = _ATTR_ALIASES.get(name, name)
        self[target_key] = value

    def __delattr__(self, name: str) -> None:
        try:
            del self[name]
        except KeyError as exc:
            raise AttributeError(
                f"'{type(self).__name__}' object has no attribute '{name}'"
            ) from exc


class DataProcessor:
    """Tiền xử lý lịch sử điều khiển thiết bị cho pipeline Recommender."""

    def __init__(
        self,
        timezone: str = DEFAULT_TIMEZONE,
        success_statuses: frozenset[str] | set[str] = DEFAULT_SUCCESS_STATUSES,
        transaction_window_minutes: int = DEFAULT_TRANSACTION_WINDOW_MINUTES,
        max_session_duration_minutes: int = DEFAULT_MAX_SESSION_MINUTES,
        assume_naive_timezone: bool = False,
        exclude_automated_sources: bool = True,
        automated_sources: frozenset[str] | set[str] = AUTOMATED_SOURCES,
        max_session_minutes: int | None = None,
        require_timezone: bool | None = None,
    ) -> None:
        effective_max_session = (
            max_session_minutes
            if max_session_minutes is not None
            else max_session_duration_minutes
        )
        effective_assume_naive = (
            (not require_timezone)
            if require_timezone is not None
            else assume_naive_timezone
        )

        if transaction_window_minutes <= 0:
            raise ValueError("transaction_window_minutes phải > 0.")
        if effective_max_session < transaction_window_minutes:
            raise ValueError(
                "max_session_duration_minutes phải >= transaction_window_minutes."
            )

        self.timezone = timezone
        self._tz = ZoneInfo(timezone)
        self.success_statuses = frozenset(s.strip().upper() for s in success_statuses)
        self.transaction_window_minutes = transaction_window_minutes
        self.max_session_duration_minutes = effective_max_session
        self.assume_naive_timezone = effective_assume_naive
        self.exclude_automated_sources = exclude_automated_sources
        self.automated_sources = frozenset(s.strip().upper() for s in automated_sources)

    def load_csv(self, csv_path: str | Path) -> pd.DataFrame:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"Không tìm thấy file lịch sử: {path}")
        return pd.read_csv(path, encoding="utf-8-sig")

    def _to_dataframe(
        self,
        raw_data: pd.DataFrame | Sequence[Mapping[str, Any]] | None,
    ) -> pd.DataFrame:
        if raw_data is None:
            return pd.DataFrame()
        if isinstance(raw_data, pd.DataFrame):
            return raw_data.copy()
        if isinstance(raw_data, (str, bytes)) or not isinstance(raw_data, Sequence):
            raise TypeError(
                "Dữ liệu đầu vào phải là pandas.DataFrame hoặc Sequence[dict]."
            )
        return pd.DataFrame(list(raw_data))

    def _parse_single_timestamp(self, raw_value: Any) -> pd.Timestamp | None:
        if raw_value is None or (isinstance(raw_value, float) and pd.isna(raw_value)):
            return None
        text = str(raw_value).strip()
        if not text:
            return None
        try:
            ts = pd.Timestamp(text)
        except Exception:
            return None
        if pd.isna(ts):
            return None

        if ts.tzinfo is None:
            if not self.assume_naive_timezone:
                return None
            ts = ts.tz_localize(self._tz)
        else:
            ts = ts.tz_convert(self._tz)
        return ts

    def _deduplicate(self, df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
        before_count = len(df)
        if before_count == 0:
            return df, 0

        id_col = next((col for col in CANDIDATE_ID_COLUMNS if col in df.columns), None)
        if id_col is None:
            deduped = df.drop_duplicates(
                subset=["device_id", "intent", "timestamp", "source"],
                keep="first",
            )
            return deduped, before_count - len(deduped)

        raw_ids = df[id_col].fillna("").astype(str).str.strip()
        has_id_mask = raw_ids != ""

        with_id = df.loc[has_id_mask].copy()
        with_id["_norm_record_id"] = raw_ids.loc[has_id_mask]
        with_id = with_id.drop_duplicates(subset=["_norm_record_id"], keep="first").drop(
            columns=["_norm_record_id"]
        )

        without_id = df.loc[~has_id_mask].drop_duplicates(
            subset=["device_id", "intent", "timestamp", "source"],
            keep="first",
        )

        combined = pd.concat([with_id, without_id], ignore_index=True)
        return combined, before_count - len(combined)

    def clean_dataframe(
        self,
        raw_data: pd.DataFrame | Sequence[Mapping[str, Any]] | None,
    ) -> tuple[pd.DataFrame, AttrDict]:
        output_columns = [
            "device_id",
            "intent",
            "timestamp",
            "local_timestamp",
            "date",
            "local_date",
            "hour",
            "minute",
            "day_of_week",
            "is_weekend",
            "status",
            "source",
            "action_key",
        ]

        df = self._to_dataframe(raw_data)
        if df.empty and len(df.columns) == 0:
            return (
                pd.DataFrame(columns=output_columns),
                AttrDict(
                    {
                        "raw_rows": 0,
                        "valid_rows": 0,
                        "dropped_missing_fields": 0,
                        "dropped_invalid_status": 0,
                        "dropped_invalid_intent": 0,
                        "dropped_invalid_timestamp": 0,
                        "dropped_automated_source": 0,
                        "dropped_duplicates": 0,
                    }
                ),
            )

        missing_cols = REQUIRED_COLUMNS - set(df.columns)
        if missing_cols:
            raise ValueError(
                f"Dữ liệu đầu vào thiếu các cột bắt buộc: {sorted(missing_cols)}"
            )

        raw_rows = len(df)
        if raw_rows == 0:
            return (
                pd.DataFrame(columns=output_columns),
                AttrDict(
                    {
                        "raw_rows": 0,
                        "valid_rows": 0,
                        "dropped_missing_fields": 0,
                        "dropped_invalid_status": 0,
                        "dropped_invalid_intent": 0,
                        "dropped_invalid_timestamp": 0,
                        "dropped_automated_source": 0,
                        "dropped_duplicates": 0,
                    }
                ),
            )

        df["device_id"] = df["device_id"].fillna("").astype(str).str.strip()
        df["intent"] = df["intent"].fillna("").astype(str).str.strip().str.upper()
        df["status"] = df["status"].fillna("").astype(str).str.strip().str.upper()

        if "source" in df.columns:
            src_series = df["source"].fillna("").astype(str).str.strip().str.upper()
            df["source"] = src_series.where(src_series != "", "UNKNOWN_SOURCE")
        else:
            df["source"] = "UNKNOWN_SOURCE"

        non_empty_dev = df["device_id"] != ""
        dropped_missing_fields = int((~non_empty_dev).sum())
        df = df.loc[non_empty_dev].copy()

        valid_status_mask = df["status"].isin(self.success_statuses)
        dropped_invalid_status = int((~valid_status_mask).sum())
        df = df.loc[valid_status_mask].copy()

        valid_intent_mask = df["intent"].isin(VALID_CONTROL_INTENTS)
        dropped_invalid_intent = int((~valid_intent_mask).sum())
        df = df.loc[valid_intent_mask].copy()

        if self.exclude_automated_sources:
            non_auto_mask = ~df["source"].isin(self.automated_sources)
            dropped_automated_source = int((~non_auto_mask).sum())
            df = df.loc[non_auto_mask].copy()
        else:
            dropped_automated_source = 0

        parsed_ts = [self._parse_single_timestamp(val) for val in df["timestamp"]]
        valid_ts_mask = [ts is not None for ts in parsed_ts]
        dropped_invalid_timestamp = int(sum(not flag for flag in valid_ts_mask))

        df = df.loc[valid_ts_mask].copy()
        valid_parsed_ts = [ts for ts in parsed_ts if ts is not None]

        if df.empty:
            return (
                pd.DataFrame(columns=output_columns),
                AttrDict(
                    {
                        "raw_rows": raw_rows,
                        "valid_rows": 0,
                        "dropped_missing_fields": dropped_missing_fields,
                        "dropped_invalid_status": dropped_invalid_status,
                        "dropped_invalid_intent": dropped_invalid_intent,
                        "dropped_invalid_timestamp": dropped_invalid_timestamp,
                        "dropped_automated_source": dropped_automated_source,
                        "dropped_duplicates": 0,
                    }
                ),
            )

        df["local_timestamp"] = pd.DatetimeIndex(valid_parsed_ts)
        df["timestamp"] = df["local_timestamp"].apply(lambda t: t.isoformat())

        df, dropped_duplicates = self._deduplicate(df)

        df = df.sort_values("local_timestamp", kind="mergesort").reset_index(drop=True)
        dt_series = df["local_timestamp"].dt
        df["date"] = dt_series.date
        df["local_date"] = df["date"]
        df["hour"] = dt_series.hour.astype(int)
        df["minute"] = dt_series.minute.astype(int)
        df["day_of_week"] = dt_series.day_of_week.astype(int)
        df["is_weekend"] = df["day_of_week"] >= 5
        df["action_key"] = df["device_id"] + ":" + df["intent"]

        report = AttrDict(
            {
                "raw_rows": raw_rows,
                "valid_rows": len(df),
                "dropped_missing_fields": dropped_missing_fields,
                "dropped_invalid_status": dropped_invalid_status,
                "dropped_invalid_intent": dropped_invalid_intent,
                "dropped_invalid_timestamp": dropped_invalid_timestamp,
                "dropped_automated_source": dropped_automated_source,
                "dropped_duplicates": dropped_duplicates,
            }
        )
        return df[output_columns], report

    def build_transactions(self, df_clean: pd.DataFrame) -> list[list[str]]:
        if df_clean is None or df_clean.empty:
            return []

        date_col = "date" if "date" in df_clean.columns else "local_date"
        transactions: list[list[str]] = []
        current_actions: list[str] = []
        session_start: pd.Timestamp | None = None
        last_ts: pd.Timestamp | None = None
        current_date = None

        gap_limit = pd.Timedelta(minutes=self.transaction_window_minutes)
        session_limit = pd.Timedelta(minutes=self.max_session_duration_minutes)

        for row in df_clean.itertuples(index=False):
            ts: pd.Timestamp = row.local_timestamp
            row_date = getattr(row, date_col)
            action_key: str = row.action_key

            if (
                session_start is None
                or last_ts is None
                or row_date != current_date
                or (ts - last_ts) > gap_limit
                or (ts - session_start) > session_limit
            ):
                if current_actions:
                    transactions.append(list(dict.fromkeys(current_actions)))
                current_actions = [action_key]
                session_start = ts
                last_ts = ts
                current_date = row_date
            else:
                current_actions.append(action_key)
                last_ts = ts

        if current_actions:
            transactions.append(list(dict.fromkeys(current_actions)))

        return transactions

    def process(
        self,
        raw_data: pd.DataFrame | Sequence[Mapping[str, Any]] | None,
    ) -> tuple[pd.DataFrame, list[list[str]], AttrDict]:
        df_clean, report = self.clean_dataframe(raw_data)
        transactions = self.build_transactions(df_clean)

        if df_clean.empty:
            report.update(
                {
                    "transaction_count": 0,
                    "active_days": 0,
                    "history_span_days": 0,
                    "history_start": None,
                    "history_end": None,
                }
            )
            return df_clean, transactions, report

        min_date = df_clean["date"].min()
        max_date = df_clean["date"].max()
        report.update(
            {
                "transaction_count": len(transactions),
                "active_days": int(df_clean["date"].nunique()),
                "history_span_days": int((max_date - min_date).days) + 1,
                "history_start": df_clean["timestamp"].iloc[0],
                "history_end": df_clean["timestamp"].iloc[-1],
            }
        )
        return df_clean, transactions, report