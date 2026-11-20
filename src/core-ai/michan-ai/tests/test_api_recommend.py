from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_recommend_cold_start() -> None:
    resp = client.post("/recommend", json={"command_history": []})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "COLD_START"
    assert body["total"] == 0
    assert body["has_recommendations"] is False
    assert body["recommendations"] == []


def test_recommend_insufficient_data() -> None:
    rows = [
        {
            "command_id": f"ins-{i}",
            "device_id": "fan-01",
            "intent": "TURN_ON_FAN",
            "timestamp": f"2026-11-{i + 1:02d}T08:00:00+07:00",
            "status": "SUCCEEDED",
            "source": "VOICE",
        }
        for i in range(5)
    ]
    resp = client.post("/recommend", json={"command_history": rows})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "INSUFFICIENT_DATA"
    assert body["total"] == 0
    assert body["metadata"]["valid_command_count"] == 5


def test_recommend_no_patterns() -> None:
    intents = [
        ("fan-01", "TURN_ON_FAN"),
        ("fan-01", "TURN_OFF_FAN"),
        ("led-01", "TURN_ON_LIGHT"),
        ("led-01", "TURN_OFF_LIGHT"),
    ]
    rows = [
        {
            "command_id": f"np-{i}",
            "device_id": intents[i % len(intents)][0],
            "intent": intents[i % len(intents)][1],
            "timestamp": f"2026-11-{i + 1:02d}T{i:02d}:15:00+07:00",
            "status": "SUCCEEDED",
            "source": "APP",
        }
        for i in range(12)
    ]
    resp = client.post("/recommend", json={"command_history": rows})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "NO_PATTERNS"
    assert body["total"] == 0
    assert body["has_recommendations"] is False


def test_recommend_ready_and_door_confirmation_safety() -> None:
    rows = [
        {
            "command_id": f"door-{i}",
            "device_id": "door-01",
            "intent": "OPEN_DOOR",
            "timestamp": f"2026-11-{i + 1:02d}T07:15:00+07:00",
            "status": "SUCCEEDED",
            "source": "VOICE",
        }
        for i in range(10)
    ]
    resp = client.post("/recommend", json={"command_history": rows})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "READY"
    assert body["total"] >= 1
    assert body["has_recommendations"] is True

    first = body["recommendations"][0]
    assert first["device_id"] == "door-01"
    assert first["intent"] == "OPEN_DOOR"
    assert first["requires_confirmation"] is True
    assert "auto_execute" not in first
    assert "executed" not in first


def test_recommend_rejects_naive_timestamp_with_422() -> None:
    rows = [
        {
            "command_id": "bad-ts-1",
            "device_id": "fan-01",
            "intent": "TURN_ON_FAN",
            "timestamp": "2026-11-10T07:15:00",  # Thiếu múi giờ
            "status": "SUCCEEDED",
            "source": "VOICE",
        }
    ]
    resp = client.post("/recommend", json={"command_history": rows})
    assert resp.status_code == 422