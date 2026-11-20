import time
import uuid

import pytest

from gateway import models
from gateway.storage import DurableStorage


@pytest.fixture
def storage(tmp_path):
    instance = DurableStorage(tmp_path / "ledger.db")
    yield instance
    instance.close()


def test_ledger_id_is_durable(tmp_path):
    path = tmp_path / "ledger.db"
    first = DurableStorage(path)
    ledger_id = first.ledger_id
    first.close()

    second = DurableStorage(path)
    try:
        assert second.ledger_id == ledger_id
    finally:
        second.close()

    other = DurableStorage(tmp_path / "other.db")
    try:
        assert other.ledger_id != ledger_id
    finally:
        other.close()


def test_settings_versioning(storage):
    settings = {"automation_mode": "Auto", "temperature_threshold": 32.0}
    assert storage.save_settings(1, settings) == "applied"
    assert storage.get_settings()["version"] == 1
    assert storage.save_settings(1, settings) == "duplicate"
    assert (
        storage.save_settings(
            1, {"automation_mode": "Suggest", "temperature_threshold": 32.0}
        )
        == "conflict"
    )
    assert storage.save_settings(0, settings) == "stale"
    changed = {"automation_mode": "Suggest", "temperature_threshold": 30.5}
    assert storage.save_settings(2, changed) == "applied"
    assert storage.get_settings()["settings"] == changed


def test_settings_validation(storage):
    with pytest.raises(models.ProtocolError):
        storage.save_settings(
            1, {"automation_mode": "Bogus", "temperature_threshold": 30}
        )
    with pytest.raises(models.ProtocolError):
        storage.save_settings(
            1, {"automation_mode": "Auto", "temperature_threshold": 30.05}
        )


def test_control_sync_merges_monotonic_fields(storage):
    first = storage.apply_control_sync(
        "00000000-0000-4000-8000-000000000001",
        "led-01",
        2,
        "2030-01-01T00:00:10.000Z",
        0,
        None,
    )
    assert first["source_revision"] == 0
    assert first["control_version"] == 2
    assert first["last_sync_id"] == "00000000-0000-4000-8000-000000000001"

    second = storage.apply_control_sync(
        "00000000-0000-4000-8000-000000000002",
        "led-01",
        1,
        "2030-01-01T00:00:05.000Z",
        5,
        None,
    )
    assert second["source_revision"] == 5
    assert second["control_version"] == 2
    assert second["manual_override_until"] == "2030-01-01T00:00:10.000Z"

    assert storage.allocate_source_revision("led-01") == 6


def test_control_sync_rejects_foreign_ledger(storage):
    with pytest.raises(models.LedgerMismatch):
        storage.apply_control_sync(
            "00000000-0000-4000-8000-000000000003",
            "fan-01",
            1,
            None,
            0,
            str(uuid.uuid4()),
        )


def test_manual_override_keeps_max_and_confirms_state(storage):
    assert storage.update_manual_override(
        "servo-01", "2030-01-01T00:00:10.000Z"
    ) == "2030-01-01T00:00:10.000Z"
    assert storage.update_manual_override(
        "servo-01", "2030-01-01T00:00:05.000Z"
    ) == "2030-01-01T00:00:10.000Z"
    assert storage.update_manual_override(
        "servo-01", "2030-01-01T00:00:20.000Z"
    ) == "2030-01-01T00:00:20.000Z"

    storage.set_confirmed_state("servo-01", "OPEN")
    assert storage.get_device_state("servo-01")["confirmed_state"] == "OPEN"


def test_manual_override_compares_instants_not_strings(storage):
    first = "2030-01-01T00:00:10+00:00"
    same_instant = "2030-01-01T07:00:10+07:00"
    later = "2030-01-01T07:00:20+07:00"
    assert storage.update_manual_override("fan-01", first) == first
    assert storage.update_manual_override("fan-01", same_instant) in (
        first,
        same_instant,
    )
    assert storage.update_manual_override("fan-01", later) == later


def make_record(cmd_id, requested_state="ON", source_revision=1):
    now = models.now_rfc3339()
    return {
        "cmd_id": cmd_id,
        "device_id": "fan-01",
        "device_sequence": 3,
        "intent": "SET_STATE",
        "requested_state": requested_state,
        "accepted_at": now,
        "dispatch_started_at": now,
        "execute_before": now,
        "manual_override_until": None,
        "original_connection_id": str(uuid.uuid4()),
        "command_source": "UI_BUTTON",
        "source_revision": source_revision,
    }


def test_command_ledger_evidence_and_receipt(storage):
    cmd_id = str(uuid.uuid4())
    storage.insert_command(make_record(cmd_id), "MAY_SEND")
    record = storage.get_command(cmd_id)
    assert record["status"] == "MAY_SEND"
    assert record["evidence"] is None

    evidence = {
        "evidence_id": str(uuid.uuid4()),
        "cmd_id": cmd_id,
        "gateway_id": "gateway-01",
        "device_id": "fan-01",
        "device_sequence": 3,
        "ledger_id": storage.ledger_id,
        "original_connection_id": record["original_connection_id"],
        "kind": "MICROBIT_ACK",
        "source_revision": 1,
        "intent": "SET_STATE",
        "requested_state": "ON",
        "outcome": "APPLIED",
        "confirmed_state": "ON",
        "error_code": None,
        "applied_at": models.now_rfc3339(),
        "gateway_ack_received_at": models.now_rfc3339(),
        "clock_quality": "TRUSTED",
        "durably_stored_at": models.now_rfc3339(),
        "stored_manual_override_until": None,
    }
    storage.save_command_evidence(cmd_id, evidence)
    stored = storage.get_command(cmd_id)
    assert stored["status"] == "EVIDENCE"
    assert stored["evidence"]["evidence_id"] == evidence["evidence_id"]
    assert storage.get_device_state("fan-01")["confirmed_state"] == "ON"

    pending = storage.list_unreceipted_evidence()
    assert [row["cmd_id"] for row in pending] == [cmd_id]

    storage.mark_command_receipt(cmd_id, "ACCEPTED", 9)
    stored = storage.get_command(cmd_id)
    assert stored["receipt_status"] == "ACCEPTED"
    assert stored["result_version"] == 9
    assert storage.list_unreceipted_evidence() == []


def test_immutable_payload_ignores_mutable_status(storage):
    cmd_id = str(uuid.uuid4())
    storage.insert_command(make_record(cmd_id), "MAY_SEND")
    record = storage.get_command(cmd_id)
    payload = storage.immutable_payload(record)
    record["status"] = "EVIDENCE"
    record["receipt_status"] = "ACCEPTED"
    assert storage.immutable_payload(record) == payload
    assert "status" not in payload


def test_telemetry_buffer_capacity_retry_and_delete(storage):
    first = "evt-1"
    second = "evt-2"
    third = "evt-3"
    for event_id in (first, second):
        assert storage.buffer_telemetry(
            event_id,
            "dht-01",
            models.now_rfc3339(),
            {"type": "telemetry.event", "event_id": event_id},
            capacity=2,
        )
    assert not storage.buffer_telemetry(
        third,
        "ldr-01",
        models.now_rfc3339(),
        {"type": "telemetry.event", "event_id": third},
        capacity=2,
    )
    assert storage.telemetry_count() == 2

    now = time.time()
    assert {r["event_id"] for r in storage.pending_telemetry(now)} == {
        first,
        second,
    }
    storage.mark_telemetry_sent(first, 100.0, now_epoch=now)
    assert {r["event_id"] for r in storage.pending_telemetry(now)} == {second}
    assert {
        r["event_id"] for r in storage.pending_telemetry(now + 101)
    } == {first, second}

    storage.set_telemetry_retry(second, now - 1)
    storage.delete_telemetry(second)
    assert storage.get_telemetry(second) is None
    assert storage.telemetry_count() == 1


def test_telemetry_quarantine_is_not_deleted(storage):
    storage.buffer_telemetry(
        "evt-q",
        "dht-01",
        models.now_rfc3339(),
        {"type": "telemetry.event", "event_id": "evt-q"},
    )
    storage.quarantine_telemetry("evt-q")
    assert storage.telemetry_count("QUARANTINED") == 1
    assert storage.pending_telemetry(time.time() + 10) == []
