"""Frontend command contracts exercised through the real Gateway and firmware."""

from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from michan_backend.commands.models import (
    CommandEvidence,
    DeviceControl,
    LedAlertObservation,
)
from tests.hardware_support import HardwareProcess, Integration
from tests.integration.test_core_transport import eventually

pytestmark = [pytest.mark.gateway_transport, pytest.mark.hardware_simulation]


def test_public_simulator_cli_controls_all_devices_without_diagnostic(gateway_host, tmp_path):
    hardware = HardwareProcess(gateway_host, tmp_path)
    try:
        hardware.start(main=True)
        rig = Integration(gateway_host, hardware)
        rig.ready()
        for device, targets in (("fan-01", ("ON", "OFF")),
                               ("led-01", ("ON", "OFF")),
                               ("servo-01", ("OPEN", "CLOSED"))):
            for target in targets:
                result = rig.execute(device, target)
                assert result["executed_status"] == "SUCCEEDED"
                rig.ready()
        assert rig.get("command-logs")["total"] == 6
    finally:
        hardware.close()


@pytest.mark.parametrize("device,targets,field", [
    ("fan-01", ("ON", "OFF"), "fan_on"),
    ("led-01", ("ON", "OFF"), "led_on"),
    ("servo-01", ("OPEN", "CLOSED"), "servo_open"),
])
def test_repeated_commands_resync_reconnect_and_original_retries(
    real_hardware, db_sessions, device, targets, field,
):
    rig = real_hardware
    initial = rig.hardware.snapshot()
    originals = []
    for cycle in range(3):
        if cycle == 2:
            rig.hardware.offline()
            rig.hardware.online()
            rig.ready()
            assert rig.hardware.snapshot()["ledger_id"] == initial["ledger_id"]
        for target in targets:
            before = rig.hardware.snapshot()["controls"][device]
            result = rig.execute(device, target)
            originals.append(result)
            snapshot = rig.hardware.wait(lambda s, before=before: (
                s["controls"][device]["control_version"] > before["control_version"]
                and s["controls"][device]["last_sync_id"] != before["last_sync_id"]
            ))
            rig.ready()
            assert snapshot["firmware"][field] == (target in {"ON", "OPEN"})
            assert len(snapshot["serial"]["commands"]) == len(originals)
            assert sum(a["cmd_id"] == result["cmd_id"] for a in snapshot["serial"]["acks"]) == 1
            with db_sessions() as session:
                control = session.get(DeviceControl, device)
                proof = session.scalar(select(CommandEvidence).where(
                    CommandEvidence.cmd_id == result["cmd_id"]))
                assert control.bound_ledger_id == snapshot["ledger_id"]
                assert proof is not None and proof.outcome == "APPLIED"
                if device == "led-01":
                    overlay = session.get(LedAlertObservation, device)
                    assert overlay.sync_id == snapshot["controls"][device]["last_sync_id"]
                    assert overlay.source_revision != proof.source_revision

    snapshot = rig.hardware.snapshot()
    for result in originals:
        retry = rig.submit(device, result["requested_state"], result["client_request_id"])
        assert retry.status_code == 200, retry.text
        for name in ("cmd_id", "device_sequence", "override_at_accept", "result_version"):
            assert retry.json()[name] == result[name]
    rig.quiet(.3)
    assert rig.hardware.snapshot()["serial"]["commands"] == snapshot["serial"]["commands"]


def test_priority_rejection_identity_survives_clear_and_requires_new_request(real_hardware):
    rig = real_hardware
    rig.settings(away_mode=True)
    rig.hardware.command("sensors", values={"distance_cm": 20})
    rig.hardware.wait(lambda s: "SECURITY" in s["firmware"]["reasons"])
    request_id = str(uuid4())
    rejected = rig.submit("led-01", "OFF", request_id)
    assert rejected.status_code == 409 and rejected.json()["code"] == "PRIORITY_BLOCKED"
    cmd_id = rejected.json()["cmd_id"]
    original = rig.get("commands/" + cmd_id)
    assert original["executed_status"] == "REJECTED"
    rig.settings(away_mode=False)
    rig.ready()
    retry = rig.submit("led-01", "OFF", request_id)
    assert retry.status_code == 409 and retry.json()["cmd_id"] == cmd_id
    assert retry.json()["code"] == "PRIORITY_BLOCKED"
    current = rig.get("commands/" + cmd_id)
    # status_as_of describes this read; the durable rejection must remain unchanged.
    assert datetime.fromisoformat(current["status_as_of"]) >= datetime.fromisoformat(original["status_as_of"])
    assert {k: v for k, v in current.items() if k != "status_as_of"} == {
        k: v for k, v in original.items() if k != "status_as_of"
    }
    conflict = rig.submit("led-01", "ON", request_id)
    assert conflict.status_code == 409 and conflict.json()["code"] == "REQUEST_ID_CONFLICT"
    assert rig.hardware.snapshot()["serial"]["commands"] == []
    rig.execute("led-01", "OFF")
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 1


def test_busy_unknown_and_rejected_retry_do_not_start_another_execution(real_hardware):
    rig = real_hardware
    rig.hardware.command("hold_acks", enabled=True)
    pending = rig.submit("fan-01", "ON")
    assert pending.status_code == 202
    command = pending.json()
    rig.hardware.wait(lambda s: s["hal"]["fan_on"] and s["serial"]["held_acks"] == 1)
    request_id = str(uuid4())
    busy = rig.submit("fan-01", "OFF", request_id)
    assert busy.status_code == 409 and busy.json()["code"] == "DEVICE_BUSY"
    rig.outcome(command["cmd_id"], "UNKNOWN")
    unresolved = rig.submit("fan-01", "OFF")
    assert unresolved.status_code == 409 and unresolved.json()["code"] == "DEVICE_RESULT_UNRESOLVED"
    retry = rig.submit("fan-01", "ON", command["client_request_id"])
    assert retry.status_code == 200 and retry.json()["executed_status"] == "UNKNOWN"
    rig.hardware.command("release_acks")
    rig.outcome(command["cmd_id"])
    retry = rig.submit("fan-01", "OFF", request_id)
    assert retry.status_code == 409 and retry.json()["cmd_id"] == busy.json()["cmd_id"]
    assert retry.json()["code"] == "DEVICE_BUSY"
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 1
    rig.execute("fan-01", "OFF")
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 2


def test_foreign_durable_ledger_cannot_replace_existing_control_binding(real_hardware, tmp_path):
    rig = real_hardware
    ledger = rig.hardware.snapshot()["ledger_id"]
    rig.hardware.stop()
    # A replacement Gateway gets its own genuine durable ledger. No binding is edited.
    rig.hardware.env["MICHAN_GATEWAY_DB"] = str(tmp_path / "replacement-ledger.db")
    rig.hardware.start()
    assert rig.hardware.snapshot()["ledger_id"] != ledger
    eventually(lambda: rig.get("gateways"),
               lambda value: value["items"][0]["connection"]["status"] == "ONLINE")
    rig.quiet()
    for device, target in (("fan-01", "ON"), ("led-01", "ON"), ("servo-01", "OPEN")):
        refused = rig.submit(device, target)
        assert refused.status_code == 409 and refused.json()["code"] == "GATEWAY_UNAVAILABLE"
    assert rig.hardware.snapshot()["serial"]["commands"] == []
