"""
Script này sinh 6 file CSV độc lập (cửa sổ 14 ngày từ 2026-11-02 Thứ Hai đến 2026-11-15 Chủ Nhật: 
gồm đúng 10 ngày thường và 4 ngày cuối tuần) vào thư mục data/recommender/, 
đồng thời xuất kèm data/recommender/expectations.json chứa hành vi nền đã cài đặt để đối chiếu tự động
"""


from __future__ import annotations

import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "data" / "recommender"
TZ = ZoneInfo("Asia/Ho_Chi_Minh")

# Cửa sổ chuẩn 14 ngày: Thứ Hai 02/11/2026 -> Chủ Nhật 15/11/2026 (10 ngày thường + 4 cuối tuần)
BASE_MONDAY = datetime(2026, 11, 2, 0, 0, 0, tzinfo=TZ)
NUM_DAYS = 14

CSV_HEADERS = ["cmd_id", "device_id", "intent", "timestamp", "status", "source"]


def _fmt_ts(day_offset: int, hour: int, minute: int, second: int = 0) -> str:
    dt = BASE_MONDAY + timedelta(
        days=day_offset,
        hours=hour,
        minutes=minute,
        seconds=second,
    )
    return dt.isoformat()


def _write_csv(file_path: Path, rows: list[dict[str, str]]) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    sorted_rows = sorted(rows, key=lambda r: (r["timestamp"], r["cmd_id"]))
    with file_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(sorted_rows)


def build_dataset_01_stable(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 01: Thói quen rất ổn định (14/14 ngày lặp lại đúng khung giờ)."""
    rows: list[dict[str, str]] = []
    seq = 1
    daily_routines = [
        ("fan-01", "TURN_ON_FAN", 6, 30, "VOICE"),
        ("fan-01", "TURN_OFF_FAN", 8, 15, "UI_BUTTON"),
        ("led-01", "TURN_ON_LIGHT", 18, 30, "VOICE"),
        ("door-01", "CLOSE_DOOR", 22, 0, "APP"),
    ]
    for day in range(NUM_DAYS):
        for device_id, intent, hour, base_min, source in daily_routines:
            minute = max(0, min(59, base_min + rng.randint(-2, 2)))
            rows.append(
                {
                    "cmd_id": f"ds01-{seq:04d}",
                    "device_id": device_id,
                    "intent": intent,
                    "timestamp": _fmt_ts(day, hour, minute, rng.randint(0, 45)),
                    "status": "SUCCEEDED",
                    "source": source,
                }
            )
            seq += 1

    expectation = {
        "dataset": "dataset_01_stable.csv",
        "description": "Thói quen rất ổn định 14/14 ngày",
        "expected_status": "READY",
        "expected_valid_commands": 56,
        "expected_time_automations": [
            {"device_id": "fan-01", "intent": "TURN_ON_FAN", "hour": 6, "day_scope": "ALL_DAYS"},
            {"device_id": "fan-01", "intent": "TURN_OFF_FAN", "hour": 8, "day_scope": "ALL_DAYS"},
            {"device_id": "led-01", "intent": "TURN_ON_LIGHT", "hour": 18, "day_scope": "ALL_DAYS"},
            {"device_id": "door-01", "intent": "CLOSE_DOOR", "hour": 22, "day_scope": "ALL_DAYS"},
        ],
        "min_consistency": 0.9,
    }
    return rows, expectation


def build_dataset_02_noisy(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 02: Thói quen nền tương đối ổn định (11/14 ngày) + nhiễu lỗi, nguồn tự động và trùng ID."""
    rows: list[dict[str, str]] = []
    seq = 1

    # 1. Hành vi nền trên 11/14 ngày (bỏ ngày 3, 8, 12)
    active_routine_days = [d for d in range(NUM_DAYS) if d not in {3, 8, 12}]
    for day in active_routine_days:
        rows.append(
            {
                "cmd_id": f"ds02-{seq:04d}",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": _fmt_ts(day, 6, 35 + rng.randint(-6, 6), 10),
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
        )
        seq += 1
        rows.append(
            {
                "cmd_id": f"ds02-{seq:04d}",
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": _fmt_ts(day, 19, 15 + rng.randint(-6, 6), 25),
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            }
        )
        seq += 1

    # 2. Nhiễu lệnh lỗi (FAILED / REJECTED / UNKNOWN) -> phải bị loại bỏ hoàn toàn
    noise_statuses = ["FAILED", "REJECTED", "UNKNOWN"]
    for idx in range(12):
        rows.append(
            {
                "cmd_id": f"ds02-err-{idx + 1:03d}",
                "device_id": ["fan-01", "led-01", "door-01"][idx % 3],
                "intent": ["TURN_OFF_FAN", "OPEN_DOOR", "TURN_OFF_LIGHT"][idx % 3],
                "timestamp": _fmt_ts(idx, 12 + (idx % 4), 10, 0),
                "status": noise_statuses[idx % len(noise_statuses)],
                "source": "VOICE",
            }
        )

    # 3. Nhiễu lệnh sinh tự động (TEMP_RULE / RECOMMENDER) -> phải bị loại để tránh vòng lặp
    for idx in range(6):
        rows.append(
            {
                "cmd_id": f"ds02-auto-{idx + 1:03d}",
                "device_id": "fan-01",
                "intent": "TURN_OFF_FAN",
                "timestamp": _fmt_ts(idx * 2, 14, 20, 0),
                "status": "SUCCEEDED",
                "source": "TEMP_RULE" if idx % 2 == 0 else "RECOMMENDER",
            }
        )

    # 4. Nhiễu bản ghi trùng lặp chính xác cmd_id (3 bản ghi)
    for dup_idx in range(3):
        rows.append(dict(rows[dup_idx]))

    # 5. Nhiễu thao tác lẻ hợp lệ ở các giờ không lặp (tối đa 1 lần/giờ)
    isolated_events = [
        (0, "door-01", "OPEN_DOOR", 10, 15),
        (2, "door-01", "OPEN_DOOR", 11, 40),
        (5, "fan-01", "TURN_OFF_FAN", 15, 5),
        (9, "led-01", "TURN_OFF_LIGHT", 23, 10),
    ]
    for day, dev, intent, hour, minute in isolated_events:
        rows.append(
            {
                "cmd_id": f"ds02-iso-{seq:04d}",
                "device_id": dev,
                "intent": intent,
                "timestamp": _fmt_ts(day, hour, minute, 0),
                "status": "SUCCEEDED",
                "source": "APP",
            }
        )
        seq += 1

    expectation = {
        "dataset": "dataset_02_noisy.csv",
        "description": "Thói quen ổn định có trộn nhiễu lỗi, nguồn tự động và trùng ID",
        "expected_status": "READY",
        "expected_valid_commands": 26,
        "expected_dropped_invalid_status": 12,
        "expected_dropped_automated_source": 6,
        "expected_dropped_duplicates": 3,
        "expected_time_automations": [
            {"device_id": "fan-01", "intent": "TURN_ON_FAN", "hour": 6, "day_scope": "ALL_DAYS"},
            {"device_id": "led-01", "intent": "TURN_ON_LIGHT", "hour": 19, "day_scope": "ALL_DAYS"},
        ],
    }
    return rows, expectation


def build_dataset_03_variable(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 03: Khung giờ sinh hoạt lệch hẳn giữa ngày thường (WEEKDAYS) và cuối tuần (WEEKENDS)."""
    rows: list[dict[str, str]] = []
    seq = 1

    for day in range(NUM_DAYS):
        current_dt = BASE_MONDAY + timedelta(days=day)
        is_weekend = current_dt.weekday() >= 5

        if not is_weekend:
            # 9/10 ngày thường đi làm sớm (nghỉ ngày Thứ Tư tuần 2: day == 9)
            if day != 9:
                rows.append(
                    {
                        "cmd_id": f"ds03-{seq:04d}",
                        "device_id": "door-01",
                        "intent": "OPEN_DOOR",
                        "timestamp": _fmt_ts(day, 7, 10 + rng.randint(-3, 3), 0),
                        "status": "SUCCEEDED",
                        "source": "VOICE",
                    }
                )
                seq += 1
                rows.append(
                    {
                        "cmd_id": f"ds03-{seq:04d}",
                        "device_id": "led-01",
                        "intent": "TURN_ON_LIGHT",
                        "timestamp": _fmt_ts(day, 17, 45 + rng.randint(-3, 3), 0),
                        "status": "SUCCEEDED",
                        "source": "UI_BUTTON",
                    }
                )
                seq += 1
        else:
            # 4/4 ngày cuối tuần dậy muộn và sinh hoạt tối muộn
            rows.append(
                {
                    "cmd_id": f"ds03-{seq:04d}",
                    "device_id": "door-01",
                    "intent": "OPEN_DOOR",
                    "timestamp": _fmt_ts(day, 9, 25 + rng.randint(-3, 3), 0),
                    "status": "SUCCEEDED",
                    "source": "VOICE",
                }
            )
            seq += 1
            rows.append(
                {
                    "cmd_id": f"ds03-{seq:04d}",
                    "device_id": "led-01",
                    "intent": "TURN_ON_LIGHT",
                    "timestamp": _fmt_ts(day, 20, 10 + rng.randint(-3, 3), 0),
                    "status": "SUCCEEDED",
                    "source": "APP",
                }
            )
            seq += 1

    expectation = {
        "dataset": "dataset_03_variable.csv",
        "description": "Khung giờ thay đổi rõ giữa ngày thường và cuối tuần",
        "expected_status": "READY",
        "expected_valid_commands": 26,
        "expected_scoped_patterns": [
            {"device_id": "door-01", "intent": "OPEN_DOOR", "hour": 7, "day_scope": "WEEKDAYS"},
            {"device_id": "led-01", "intent": "TURN_ON_LIGHT", "hour": 17, "day_scope": "WEEKDAYS"},
            {"device_id": "door-01", "intent": "OPEN_DOOR", "hour": 9, "day_scope": "WEEKENDS"},
            {"device_id": "led-01", "intent": "TURN_ON_LIGHT", "hour": 20, "day_scope": "WEEKENDS"},
        ],
    }
    return rows, expectation


def build_dataset_04_association(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 04: Nhiều thiết bị thường bật/đóng cùng nhau ở các khung giờ xoay vòng (không cố định giờ)."""
    rows: list[dict[str, str]] = []
    seq = 1

    # Cặp A: OPEN_DOOR + TURN_ON_LIGHT xảy ra trên 10 ngày ở 10 giờ khác nhau (mỗi giờ tối đa 1 lần)
    morning_hours = [6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
    for idx, day in enumerate(range(10)):
        h = morning_hours[idx]
        m = rng.randint(5, 45)
        rows.append(
            {
                "cmd_id": f"ds04-{seq:04d}",
                "device_id": "door-01",
                "intent": "OPEN_DOOR",
                "timestamp": _fmt_ts(day, h, m, 0),
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
        )
        seq += 1
        rows.append(
            {
                "cmd_id": f"ds04-{seq:04d}",
                "device_id": "led-01",
                "intent": "TURN_ON_LIGHT",
                "timestamp": _fmt_ts(day, h, m + 2, 15),
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
        )
        seq += 1

    # Cặp B: CLOSE_DOOR + TURN_ON_FAN xảy ra trên 10 ngày ở các giờ tối xoay vòng (mỗi giờ tối đa 2 lần)
    evening_hours = [18, 19, 20, 21, 22, 23, 18, 19, 20, 21]
    for idx, day in enumerate(range(4, 14)):
        h = evening_hours[idx]
        m = rng.randint(5, 45)
        rows.append(
            {
                "cmd_id": f"ds04-{seq:04d}",
                "device_id": "door-01",
                "intent": "CLOSE_DOOR",
                "timestamp": _fmt_ts(day, h, m, 0),
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            }
        )
        seq += 1
        rows.append(
            {
                "cmd_id": f"ds04-{seq:04d}",
                "device_id": "fan-01",
                "intent": "TURN_ON_FAN",
                "timestamp": _fmt_ts(day, h, m + 2, 30),
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            }
        )
        seq += 1

    expectation = {
        "dataset": "dataset_04_association.csv",
        "description": "Các cặp hành động đi kèm nhau trong phiên 10 phút nhưng lệch giờ giữa các ngày",
        "expected_status": "READY",
        "expected_valid_commands": 40,
        "expected_time_automation_count": 0,
        "expected_scenarios": [
            ["door-01:OPEN_DOOR", "led-01:TURN_ON_LIGHT"],
            ["door-01:CLOSE_DOOR", "fan-01:TURN_ON_FAN"],
        ],
    }
    return rows, expectation


def build_dataset_05_frequency(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 05: Tần suất sử dụng thiết bị chênh lệch rõ (fan-01 chiếm đa số, door-01 rất hiếm)."""
    rows: list[dict[str, str]] = []
    seq = 1

    # 1. fan-01: 26 lệnh rải đều 14 ngày ở các giờ khác nhau (không cố định giờ)
    fan_slots = [
        (0, 7), (0, 14), (1, 8), (1, 15), (2, 9), (2, 16),
        (3, 10), (3, 17), (4, 11), (4, 18), (5, 12), (5, 19),
        (6, 13), (6, 20), (7, 7), (7, 21), (8, 8), (8, 22),
        (9, 9), (9, 14), (10, 10), (10, 15), (11, 11), (12, 12),
        (13, 13), (13, 16),
    ]
    for idx, (day, hour) in enumerate(fan_slots):
        intent = "TURN_ON_FAN" if idx % 2 == 0 else "TURN_OFF_FAN"
        rows.append(
            {
                "cmd_id": f"ds05-{seq:04d}",
                "device_id": "fan-01",
                "intent": intent,
                "timestamp": _fmt_ts(day, hour, rng.randint(5, 50), 0),
                "status": "SUCCEEDED",
                "source": "VOICE",
            }
        )
        seq += 1

    # 2. led-01: 12 lệnh rải trên 6 ngày
    led_slots = [
        (1, 19), (2, 20), (3, 21), (4, 22), (5, 6), (6, 7),
        (8, 19), (9, 20), (10, 21), (11, 22), (12, 6), (13, 7),
    ]
    for idx, (day, hour) in enumerate(led_slots):
        intent = "TURN_ON_LIGHT" if idx % 2 == 0 else "TURN_OFF_LIGHT"
        rows.append(
            {
                "cmd_id": f"ds05-{seq:04d}",
                "device_id": "led-01",
                "intent": intent,
                "timestamp": _fmt_ts(day, hour, rng.randint(5, 50), 0),
                "status": "SUCCEEDED",
                "source": "UI_BUTTON",
            }
        )
        seq += 1

    # 3. door-01: chỉ 2 lệnh hiếm hoi trong suốt 14 ngày
    for day, intent, hour in [(2, "OPEN_DOOR", 11), (10, "CLOSE_DOOR", 17)]:
        rows.append(
            {
                "cmd_id": f"ds05-{seq:04d}",
                "device_id": "door-01",
                "intent": intent,
                "timestamp": _fmt_ts(day, hour, 20, 0),
                "status": "SUCCEEDED",
                "source": "APP",
            }
        )
        seq += 1

    expectation = {
        "dataset": "dataset_05_frequency.csv",
        "description": "Tần suất sử dụng chênh lệch mạnh giữa quạt (65%), đèn (30%) và cửa (5%)",
        "expected_valid_commands": 40,
        "expected_device_counts": {
            "fan-01": 26,
            "led-01": 12,
            "door-01": 2,
        },
        "expected_top_device": "fan-01",
        "forbidden_automation_devices": ["door-01"],
    }
    return rows, expectation


def build_dataset_06_random(rng: random.Random) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Bộ 06: Hành vi ngẫu nhiên, phân tán — tuyệt đối không được sinh đề xuất thiếu căn cứ."""
    rows: list[dict[str, str]] = []
    # 18 sự kiện trải đều trên 14 ngày: mỗi (device_id, intent, hour) xuất hiện tối đa 1 lần,
    # và các sự kiện cùng ngày cách nhau >= 3 tiếng (không tạo phiên kết hợp).
    scattered_events = [
        (0, "fan-01", "TURN_ON_FAN", 7, 12),
        (0, "led-01", "TURN_OFF_LIGHT", 21, 40),
        (1, "door-01", "OPEN_DOOR", 9, 5),
        (2, "led-01", "TURN_ON_LIGHT", 18, 22),
        (3, "fan-01", "TURN_OFF_FAN", 11, 48),
        (3, "door-01", "CLOSE_DOOR", 22, 15),
        (4, "led-01", "TURN_ON_LIGHT", 6, 33),
        (5, "fan-01", "TURN_ON_FAN", 14, 19),
        (6, "door-01", "OPEN_DOOR", 16, 44),
        (7, "led-01", "TURN_OFF_LIGHT", 8, 27),
        (8, "fan-01", "TURN_OFF_FAN", 19, 10),
        (9, "door-01", "CLOSE_DOOR", 12, 51),
        (10, "fan-01", "TURN_ON_FAN", 20, 8),
        (10, "led-01", "TURN_ON_LIGHT", 10, 14),
        (11, "door-01", "OPEN_DOOR", 13, 36),
        (12, "led-01", "TURN_OFF_LIGHT", 23, 5),
        (13, "fan-01", "TURN_OFF_FAN", 15, 29),
        (13, "door-01", "CLOSE_DOOR", 17, 50),
    ]
    for idx, (day, device_id, intent, hour, minute) in enumerate(scattered_events, start=1):
        rows.append(
            {
                "cmd_id": f"ds06-{idx:04d}",
                "device_id": device_id,
                "intent": intent,
                "timestamp": _fmt_ts(day, hour, minute, rng.randint(0, 50)),
                "status": "SUCCEEDED",
                "source": ["VOICE", "UI_BUTTON", "APP"][idx % 3],
            }
        )

    expectation = {
        "dataset": "dataset_06_random.csv",
        "description": "Dữ liệu ngẫu nhiên phân tán, không có quy luật lặp lại",
        "expected_status": "NO_PATTERNS",
        "expected_valid_commands": 18,
        "expected_total_recommendations": 0,
    }
    return rows, expectation


def generate_all() -> dict[str, Any]:
    rng = random.Random(42)
    builders = [
        ("dataset_01_stable.csv", build_dataset_01_stable),
        ("dataset_02_noisy.csv", build_dataset_02_noisy),
        ("dataset_03_variable.csv", build_dataset_03_variable),
        ("dataset_04_association.csv", build_dataset_04_association),
        ("dataset_05_frequency.csv", build_dataset_05_frequency),
        ("dataset_06_random.csv", build_dataset_06_random),
    ]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    expectations: dict[str, Any] = {}

    for filename, builder_fn in builders:
        rows, exp = builder_fn(rng)
        csv_path = OUTPUT_DIR / filename
        _write_csv(csv_path, rows)
        expectations[filename] = exp
        print(f"[OK] Đã tạo {csv_path.relative_to(PROJECT_ROOT)} ({len(rows)} dòng)")

    exp_path = OUTPUT_DIR / "expectations.json"
    exp_path.write_text(
        json.dumps(expectations, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[OK] Đã xuất file kỳ vọng kiểm thử: {exp_path.relative_to(PROJECT_ROOT)}")
    return expectations


if __name__ == "__main__":
    generate_all()