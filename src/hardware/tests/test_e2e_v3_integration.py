import asyncio

import pytest

from firmware import config as fw_config
from gateway import models
from tests.support import gateway_harness, wait_until


def run(coro):
    return asyncio.run(coro)


def test_handshake_settings_alarm_led_and_fan_command(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            assert backend.handshakes == 1
            assert backend.connection_id is not None

            for device in ("fan-01", "servo-01"):
                synced = await backend.send_control_sync(device)
                receipt = await backend.wait_for(
                    "control.applied",
                    predicate=lambda f: f["device_id"] == device,
                )
                assert receipt["sync_id"] == synced["sync_id"]
                assert receipt["ledger_id"] == h.storage.ledger_id
                assert receipt["clock_status"] == "TRUSTED"

            sync = await backend.send_control_sync("led-01")
            applied = await backend.wait_for(
                "control.applied",
                predicate=lambda f: f["device_id"] == "led-01",
            )
            assert applied["sync_id"] == sync["sync_id"]
            assert applied["device_id"] == "led-01"
            assert applied["source_revision_floor"] == 0
            assert applied["ledger_id"] == h.storage.ledger_id
            assert applied["clock_status"] == "TRUSTED"

            first_led = await backend.wait_for("led.alert.state")
            assert first_led["sync_id"] == sync["sync_id"]
            assert first_led["state"] == "INACTIVE"
            assert first_led["report_sequence"] == 1

            refreshed = await backend.wait_for(
                "led.alert.state",
                predicate=lambda f: f["report_sequence"] == 2,
            )
            assert refreshed["source_revision"] == first_led["source_revision"]

            await backend.send_settings(1, "Auto", 32.5)
            settings_applied = await backend.wait_for("settings.applied")
            assert settings_applied["config_version"] == 1
            stored = h.storage.get_settings()
            assert stored["version"] == 1
            assert stored["settings"] == {
                "automation_mode": "Auto",
                "temperature_threshold": 32.5,
            }

            await backend.send_alarm(1, True, True)
            alarm_applied = await backend.wait_for("alarm.applied")
            assert alarm_applied["version"] == 1
            assert alarm_applied["delivery_status"] == "SIMULATED"
            active = await backend.wait_for(
                "led.alert.state",
                predicate=lambda f: f["state"] == "ACTIVE",
            )
            assert "SECURITY" in active["reasons"]
            await wait_until(lambda: True in h.hal.buzzer_history, timeout=3)
            assert h.hal.lcd_lines[0] == fw_config.LCD_SECURITY_LINE1
            assert any(
                color in (fw_config.LED_SECURITY_A, fw_config.LED_SECURITY_B)
                for color in h.hal.led_history
            )

            auto_cmd = await backend.send_command(
                "servo-01",
                "OPEN",
                command_source="TEMP_RULE",
                manual_override_until=None,
                auto_lock=False,
            )
            auto_evidence = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == auto_cmd,
                )
            )["evidence"]
            assert auto_evidence["outcome"] == "APPLIED"
            assert h.hal.servo_angle == fw_config.SERVO_OPEN_ANGLE

            cmd_id = await backend.send_command("fan-01", "ON")
            evidence_frame = await backend.wait_for(
                "command.evidence",
                predicate=lambda f: f["evidence"]["cmd_id"] == cmd_id,
            )
            evidence = evidence_frame["evidence"]
            assert evidence["kind"] == "MICROBIT_ACK"
            assert evidence["outcome"] == "APPLIED"
            assert evidence["confirmed_state"] == "ON"
            assert evidence["source_revision"] >= 1
            assert evidence["ledger_id"] == h.storage.ledger_id
            assert h.hal.fan_on is True
            assert h.hal.apply_counts["fan-01"] == 1

            await backend.send_receipt(cmd_id, evidence["evidence_id"], "ACCEPTED")
            await wait_until(
                lambda: h.storage.get_command(cmd_id)["receipt_status"]
                == "ACCEPTED"
            )

            await backend.send_query(cmd_id)
            result = await backend.wait_for(
                "command.query_result",
                predicate=lambda f: f["cmd_id"] == cmd_id,
            )
            assert result["lookup_status"] == "EVIDENCE"
            assert result["evidence"]["evidence_id"] == evidence["evidence_id"]

            heartbeat = await backend.send_heartbeat()
            assert heartbeat["type"] == "heartbeat.response"

    run(scenario())


def test_refusals_never_reach_the_firmware(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            await backend.send_control_sync("led-01")
            await backend.wait_for("control.applied")
            await backend.send_alarm(1, True, True)
            await backend.wait_for(
                "led.alert.state", predicate=lambda f: f["state"] == "ACTIVE"
            )
            apply_counts = dict(h.hal.apply_counts)

            expired = await backend.send_command(
                "fan-01", "ON", executes_in=-1.0
            )
            expired_evidence = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == expired,
                )
            )["evidence"]
            assert expired_evidence["kind"] == "NEVER_FORWARDED"
            assert expired_evidence["error_code"] == "COMMAND_EXPIRED"

            blocked = await backend.send_command(
                "servo-01",
                "OPEN",
                command_source="TEMP_RULE",
            )
            blocked_evidence = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == blocked,
                )
            )["evidence"]
            assert blocked_evidence["error_code"] == "PRIORITY_BLOCKED"

            led_cmd = await backend.send_command("led-01", "OFF")
            led_evidence = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == led_cmd,
                )
            )["evidence"]
            assert led_evidence["error_code"] == "PRIORITY_BLOCKED"

            assert h.hal.apply_counts["fan-01"] == apply_counts["fan-01"]
            assert h.hal.apply_counts["servo-01"] == apply_counts["servo-01"]

            await wait_until(
                lambda: h.storage.get_command(expired)["evidence"] is not None
            )
            assert h.storage.get_command(led_cmd)["status"] == "NEVER_FORWARDED"

    run(scenario())


def test_ack_timeout_keeps_command_unresolved(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            h.yolo.stop()
            cmd_id = await h.backend.send_command("fan-01", "ON")
            await wait_until(
                lambda: (h.storage.get_command(cmd_id) or {}).get("status")
                == "MAY_SEND",
                timeout=3,
            )
            await asyncio.sleep(1.2)
            assert h.storage.get_command(cmd_id)["evidence"] is None
            assert not any(
                f["evidence"]["cmd_id"] == cmd_id
                for f in h.backend.frames("command.evidence")
            )

            await h.backend.send_query(cmd_id)
            result = await h.backend.wait_for(
                "command.query_result",
                predicate=lambda f: f["cmd_id"] == cmd_id,
            )
            assert result["lookup_status"] == "UNRESOLVED"
            assert result["evidence"] is None

    run(scenario())


def test_untrusted_clock_refuses_all_commands(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path, clock_trusted=False) as h:
            cmd_id = await h.backend.send_command("fan-01", "ON")
            evidence = (
                await h.backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == cmd_id,
                )
            )["evidence"]
            assert evidence["error_code"] == "CLOCK_UNTRUSTED"
            assert evidence["clock_quality"] == "UNTRUSTED"
            assert h.hal.fan_on is False

    run(scenario())


def test_telemetry_accepted_and_buffer_drains(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            events = await h.backend.wait_for_telemetry(3, timeout=5)
            assert {event["sensor_id"] for event in events[:3]} == {
                "dht-01",
                "ldr-01",
                "reed-01",
            }
            for event in events:
                assert event["schema_version"] == 3
                assert event["event_id"]
                assert event["measured_at"]
            await wait_until(lambda: h.storage.telemetry_count() == 0)
            dht = next(e for e in events if e["sensor_id"] == "dht-01")
            assert set(dht["measurements"]) == {"temperature", "humidity"}
            reed = next(e for e in events if e["sensor_id"] == "reed-01")
            assert reed["measurements"]["door_open"] in (0, 1)

    run(scenario())


def test_telemetry_buffered_while_offline_is_replayed(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            backend.auto_telemetry_result = False
            before = len(backend.telemetry_events)
            await wait_until(
                lambda: len(backend.telemetry_events) > before, timeout=5
            )
            await wait_until(lambda: h.storage.telemetry_count() > 0)

            await backend.disconnect(1011)
            await wait_until(lambda: backend.handshakes >= 2, timeout=10)

            backend.auto_telemetry_result = True
            await wait_until(lambda: h.storage.telemetry_count() == 0, timeout=10)

            replays = [
                event for event in backend.telemetry_events if event["is_replay"]
            ]
            assert replays
            assert replays[0]["event_id"]

    run(scenario())


def test_rate_limited_telemetry_is_retried_with_replay_flag(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            backend.telemetry_disposition = "RATE_LIMITED"
            backend.telemetry_retry_after = 0.05

            await wait_until(
                lambda: any(e.get("is_replay") for e in backend.telemetry_events),
                timeout=10,
            )
            replay = next(e for e in backend.telemetry_events if e["is_replay"])
            assert replay["event_id"]

            backend.telemetry_disposition = "ACCEPTED"
            backend.telemetry_retry_after = None
            await wait_until(lambda: h.storage.telemetry_count() == 0, timeout=10)

    run(scenario())


def test_duplicate_command_reuses_evidence_without_reapplying(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            frame = await backend.send_command(
                "fan-01", "ON", return_frame=True
            )
            cmd_id = frame["cmd_id"]
            first = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == cmd_id,
                )
            )["evidence"]
            applies = h.hal.apply_counts["fan-01"]

            await backend.send(frame)
            await backend.wait_for_count("command.evidence", 2, timeout=5)
            evidences = backend.frames("command.evidence")
            second = evidences[-1]["evidence"]
            assert second["evidence_id"] == first["evidence_id"]
            assert second["cmd_id"] == cmd_id
            assert h.hal.apply_counts["fan-01"] == applies

            conflict = dict(frame)
            conflict["requested_state"] = "OFF"
            with pytest.raises(models.CommandConflict):
                await h.service._handle_frame(conflict)

    run(scenario())


def test_unreceipted_evidence_is_resent_after_reconnect(tmp_path):
    async def scenario():
        async with gateway_harness(tmp_path) as h:
            backend = h.backend
            cmd_id = await backend.send_command("servo-01", "OPEN")
            evidence = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == cmd_id,
                )
            )["evidence"]
            assert h.storage.get_command(cmd_id)["receipt_status"] is None

            after = len(backend.received)
            await backend.disconnect(1011)
            await wait_until(lambda: backend.handshakes >= 2, timeout=10)
            resent = await backend.wait_for(
                "command.evidence",
                predicate=lambda f: f["evidence"]["evidence_id"]
                == evidence["evidence_id"],
                after=after,
                timeout=10,
            )
            assert resent["evidence"]["cmd_id"] == cmd_id

    run(scenario())
