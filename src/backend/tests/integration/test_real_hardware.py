"""Loopback acceptance of the software chain, not physical hardware acceptance."""

import pytest
from sqlalchemy import select

from michan_backend.commands.models import CommandEvidence
from tests.integration.test_core_transport import eventually

pytestmark = [pytest.mark.gateway_transport, pytest.mark.hardware_simulation]


def test_connect_settings_sensors_and_commands(real_hardware, db_sessions):
    rig = real_hardware
    rig.settings(temperature_threshold=31.5)
    rig.hardware.wait(lambda s: s["firmware"]["temp_threshold"] == 31.5)
    rig.hardware.command("sensors", values={"temperature": 26.5, "humidity": 62, "light": 321})
    readings = eventually(lambda: rig.get("sensors/latest"), lambda s: any(
        item["quantities"].get("temperature", {}).get("value") == 26.5 for item in s["items"]))
    assert {s["sensor_id"] for s in readings["items"]} == {"dht-01", "ldr-01", "reed-01"}
    for device, targets in (("fan-01", ("ON", "OFF")),
                            ("servo-01", ("OPEN", "CLOSED"))):
        for target in targets:
            command = rig.execute(device, target)
            snapshot = rig.hardware.snapshot()
            field = {"fan-01": "fan_on", "led-01": "led_on", "servo-01": "servo_open"}[device]
            assert snapshot["firmware"][field] == (target in {"ON", "OPEN"})
            assert sum(c["cmd_id"] == command["cmd_id"] for c in snapshot["serial"]["commands"]) == 1
            with db_sessions() as session:
                proof = session.scalar(select(CommandEvidence).where(CommandEvidence.cmd_id == command["cmd_id"]))
                assert proof is not None and proof.outcome == "APPLIED" and proof.kind == "MICROBIT_ACK"
            # HTTP retry must return the same command and never touch Serial again.
            retried = rig.submit(device, target, command["client_request_id"])
            assert retried.status_code == 200 and retried.json()["cmd_id"] == command["cmd_id"]
            rig.quiet(.2)
            assert rig.hardware.snapshot()["serial"]["commands"] == snapshot["serial"]["commands"]
    assert rig.get("command-logs")["total"] == 4


@pytest.mark.parametrize("target", ["ON", "OFF"])
def test_first_led_command_matches_firmware(real_hardware, target):
    rig = real_hardware
    command = rig.execute("led-01", target)
    snapshot = rig.hardware.snapshot()
    assert snapshot["firmware"]["led_on"] == (target == "ON")
    assert len(snapshot["serial"]["commands"]) == 1
    assert rig.submit("led-01", target, command["client_request_id"]).json()["cmd_id"] == command["cmd_id"]
    rig.quiet()
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 1


def test_ack_loss_reconnect_and_both_process_restarts_never_reexecute(real_hardware):
    rig = real_hardware
    rig.hardware.command("hold_acks", enabled=True)
    response = rig.submit("fan-01", "ON")
    assert response.status_code == 202, response.text
    command = response.json()
    rig.hardware.wait(lambda s: s["hal"]["fan_on"] and s["serial"]["held_acks"] == 1)
    unknown = rig.outcome(command["cmd_id"], "UNKNOWN")
    assert unknown["error_code"] == "ACK_TIMEOUT" and unknown["completed_at"] is None
    rig.hardware.offline()
    rig.hardware.online()
    rig.ready()
    retried = rig.submit("fan-01", "ON", command["client_request_id"])
    assert retried.status_code == 200 and retried.json()["executed_status"] == "UNKNOWN"
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 1
    ledger = rig.hardware.snapshot()["ledger_id"]
    rig.hardware.stop(crash=True)  # Loses the firmware ACK ring, keeps only the durable ledger.
    rig.host.stop()
    rig.host.start()
    rig.headers = rig.host.login()
    rig.hardware.start()
    rig.ready()
    assert rig.hardware.snapshot()["ledger_id"] == ledger
    assert rig.outcome(command["cmd_id"], "UNKNOWN")["completed_at"] is None
    retried = rig.submit("fan-01", "ON", command["client_request_id"])
    assert retried.status_code == 200
    blocked = rig.submit("fan-01", "OFF")
    assert blocked.status_code == 409 and blocked.json()["code"] == "DEVICE_RESULT_UNRESOLVED"
    rig.quiet()
    assert rig.hardware.snapshot()["serial"]["commands"] == []


def test_late_original_ack_resolves_unknown_without_new_execution(real_hardware):
    rig = real_hardware
    rig.hardware.command("hold_acks", enabled=True)
    response = rig.submit("servo-01", "OPEN")
    assert response.status_code == 202
    cmd_id = response.json()["cmd_id"]
    rig.hardware.wait(lambda s: s["serial"]["held_acks"] == 1)
    rig.outcome(cmd_id, "UNKNOWN")
    rig.hardware.command("release_acks")
    rig.outcome(cmd_id)
    snapshot = rig.hardware.snapshot()
    assert snapshot["hal"]["servo_open"] and snapshot["hal"]["apply_counts"]["servo-01"] == 1
    assert len(snapshot["serial"]["commands"]) == 1


def test_away_led_buzzer_and_clear_never_restore_old_led_command(real_hardware):
    rig = real_hardware
    rig.execute("led-01", "ON")
    rig.settings(away_mode=True)
    rig.hardware.command("sensors", values={"distance_cm": 20})
    snapshot = rig.hardware.wait(lambda s: "SECURITY" in s["firmware"]["reasons"]
                                 and True in s["hal"]["buzzer_history"])
    alerts = eventually(lambda: rig.get("alerts"), lambda a: a["alarm_output"]["desired"] == "ACTIVE"
                        and a["alarm_output"]["delivery_status"] == "SIMULATED")
    assert alerts["alarm_output"]["hardware_verified"] is False
    blocked = rig.submit("led-01", "OFF")
    assert blocked.status_code == 409 and blocked.json()["code"] == "PRIORITY_BLOCKED"
    assert rig.hardware.snapshot()["serial"]["commands"] == snapshot["serial"]["commands"]
    rig.settings(away_mode=False)
    cleared = rig.hardware.wait(lambda s: s["firmware"]["led_alert"] == "INACTIVE"
                                and not s["hal"]["buzzer_on"] and not s["firmware"]["led_on"])
    assert cleared["hal"]["led_color"] == [0, 0, 0]
    assert cleared["serial"]["commands"] == snapshot["serial"]["commands"]
    rig.ready()  # Firmware clearing and backend receipt commit are asynchronous.
    rig.execute("led-01", "ON")


def test_manual_lock_survives_reconnect_and_suppresses_offline_auto(real_hardware):
    rig = real_hardware
    command = rig.execute("fan-01", "OFF")
    rig.settings(automation_mode="Auto")
    rig.hardware.command("sensors", values={"temperature": 35})
    rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 35)
    rig.quiet()
    assert rig.get("suggestions")["items"] == []
    rig.hardware.offline()
    offline = rig.hardware.wait(lambda s: s["firmware"]["offline_auto"] and s["firmware"]["fan_locked"])
    assert not offline["hal"]["fan_on"]
    rig.hardware.online()
    rig.ready()
    control = rig.hardware.snapshot()["controls"]["fan-01"]
    assert control["manual_override_until"] == command["override_at_accept"]
    rig.quiet()
    assert not rig.hardware.snapshot()["hal"]["fan_on"]
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 1


def test_v3_heartbeat_and_invalid_auth_do_not_replace_live_gateway(real_hardware):
    from websockets.exceptions import InvalidStatus

    rig = real_hardware
    before = rig.hardware.snapshot()
    assert before["subprotocol"] == "michan.gateway.v3"
    with pytest.raises(InvalidStatus) as error:
        rig.host.connect(additional_headers={"Authorization": "Bearer invalid-test-key"},
                         subprotocols=["michan.gateway.v3"])
    assert error.value.response.status_code == 401
    # The production 20s challenge must actually reach this Gateway and be answered.
    after = rig.hardware.wait(lambda s: s["heartbeat_at"] > before["heartbeat_at"] + 1, seconds=25)
    rig.quiet(.3)
    assert after["connection_id"] == before["connection_id"]
    assert rig.get("gateways")["items"][0]["connection"]["status"] == "ONLINE"


@pytest.mark.parametrize("mode", ["Suggest", "Auto"])
def test_temperature_threshold_suggest_confirm_and_auto(real_hardware, mode):
    rig = real_hardware
    rig.unlocked_fan_off()
    rig.settings(automation_mode=mode)
    rig.hardware.command("sensors", values={"temperature": 32})
    rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 32)
    rig.quiet()
    assert rig.get("suggestions")["items"] == []
    assert not rig.hardware.snapshot()["hal"]["fan_on"]
    rig.hardware.command("sensors", values={"temperature": 33})
    if mode == "Suggest":
        suggestion = eventually(lambda: rig.get("suggestions"), lambda s: bool(s["items"]))["items"][0]
        assert suggestion["source"] == "TEMP_RULE" and suggestion["status"] == "PENDING"
        assert not rig.hardware.snapshot()["hal"]["fan_on"]
        result = rig.host.http.post("/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision",
                                   headers=rig.headers, json={"decision": "CONFIRM"})
        assert result.status_code == 200, result.text
        command = rig.outcome(result.json()["cmd_id"])
        assert command["command_source"] == "SUGGESTION_CONFIRM"
    else:
        rig.hardware.wait(lambda s: s["hal"]["fan_on"])
        command = eventually(lambda: rig.get("command-logs")["items"], lambda rows: any(
            c["command_source"] == "TEMP_RULE" and c["executed_status"] == "SUCCEEDED" for c in rows))
        command = next(c for c in command if c["command_source"] == "TEMP_RULE")
    assert command["override_at_accept"] is None
    assert rig.hardware.snapshot()["hal"]["fan_history"] == [False, True]


def test_offline_buffer_replay_preserves_identity_without_new_automation(real_hardware, db_sessions):
    from michan_backend.dashboard.models import SensorEvent

    rig = real_hardware
    rig.unlocked_fan_off()
    rig.hardware.offline()
    rig.hardware.command("sensors", values={"temperature": 35})
    rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 35)
    rig.quiet(1.5)
    buffered = rig.hardware.snapshot()["pending_telemetry"]
    assert len(buffered) >= 3 and not rig.hardware.snapshot()["hal"]["fan_on"]  # Suggest offline.
    ids = {r["event_id"] for r in buffered}
    # A live event may already be committed while its receipt was lost at disconnect.
    # Replaying that ID must preserve its original flag, not rewrite accepted history.
    with db_sessions() as session:
        before = {e.event_id: e.is_replay for e in session.scalars(
            select(SensorEvent).where(SensorEvent.event_id.in_(ids))
        )}
    unsent = {r["event_id"] for r in buffered if r["attempts"] == 0}
    assert len(unsent) >= 3 and not unsent.intersection(before)
    rig.hardware.command("sensors", values={"temperature": 25})
    rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 25)
    rig.hardware.online()
    rig.ready()
    rig.hardware.wait(lambda s: not ids.intersection(r["event_id"] for r in s["pending_telemetry"]), seconds=20)
    with db_sessions() as session:
        events = session.scalars(select(SensorEvent).where(SensorEvent.event_id.in_(ids))).all()
        assert len(events) == len(ids)
        assert all(e.is_replay for e in events if e.event_id in unsent)
        assert all(e.is_replay == before[e.event_id] for e in events if e.event_id in before)
        original = {r["event_id"]: r["measured_at"] for r in buffered}
        from datetime import datetime
        assert all(e.measured_at == datetime.fromisoformat(original[e.event_id]) for e in events)
    assert rig.get("suggestions")["items"] == []
    assert len(rig.hardware.snapshot()["serial"]["commands"]) == 2
