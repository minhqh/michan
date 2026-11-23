"""Unmet hardware acceptance criteria, run with --runxfail to expose the failures.

Only the final, named acceptance check is expected to fail. Setup failures remain
errors. A hardware fix causes strict XPASS so the handoff must be reviewed.
"""

import pytest

pytestmark = [pytest.mark.gateway_transport, pytest.mark.hardware_simulation]


class HardwareGap(AssertionError):
    """One precisely identified hardware-owned acceptance criterion is unmet."""


def require_hardware(condition, description):
    if not condition:
        raise HardwareGap(description)


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-01: Gateway invents applied_at from ACK receipt")
def test_ack_without_execution_time_keeps_applied_at_absent(real_hardware):
    rig = real_hardware
    result = rig.execute("fan-01", "ON")
    snapshot = rig.hardware.snapshot()
    original = next(a for a in snapshot["serial"]["acks"] if a["cmd_id"] == result["cmd_id"])
    record = rig.hardware.command("command_record", cmd_id=result["cmd_id"])["record"]
    require_hardware(
        record["evidence"]["applied_at"] == original.get("applied_at"),
        "Firmware ACK has no execution timestamp, but Gateway reports non-null applied_at with TRUSTED clock",
    )


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-02: offline firmware uses >= instead of >")
def test_offline_temperature_equal_to_threshold_does_not_turn_on(real_hardware):
    rig = real_hardware
    rig.settings(automation_mode="Auto", temperature_threshold=32)
    rig.hardware.offline()
    rig.hardware.command("sensors", values={"temperature": 32})
    snapshot = rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 32
                                 and s["firmware"]["offline_auto"])
    require_hardware(not snapshot["hal"]["fan_on"], "Fan turned on offline at exactly 32 C / threshold 32 C")


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-03: no OFFLINE_RULE event ingress exists in v3")
def test_offline_fan_execution_is_reported_after_reconnect(real_hardware):
    rig = real_hardware
    rig.settings(automation_mode="Auto")
    rig.hardware.offline()
    rig.hardware.command("sensors", values={"temperature": 33})
    rig.hardware.wait(lambda s: s["hal"]["fan_on"])
    rig.hardware.command("sensors", values={"temperature": 25})
    rig.hardware.wait(lambda s: s["firmware"]["temperature"] == 25)
    rig.hardware.online()
    rig.ready()
    rig.quiet(2)
    commands = rig.get("command-logs")["items"]
    require_hardware(any(c["command_source"] == "OFFLINE_RULE" for c in commands),
                     "Firmware fan is ON but backend has no OFFLINE_RULE execution/history; protocol extension requires review")


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-04: LED control resync reuses command ACK revision")
def test_led_remains_command_ready_after_manual_control_resync(real_hardware):
    rig = real_hardware
    before = rig.hardware.snapshot()["controls"]["led-01"]["control_version"]
    rig.execute("led-01", "ON")
    rig.hardware.wait(lambda s: s["controls"]["led-01"]["control_version"] > before
                      and s["led"]["report_sequence"] >= 2)
    rig.quiet()
    result = rig.submit("led-01", "OFF")
    require_hardware(result.status_code == 202,
                     "Second LED command rejected after control resync: " + result.text)
    rig.outcome(result.json()["cmd_id"])


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-05: distance sensor ok=false becomes valid door_open")
def test_failed_door_sensor_is_not_reported_as_valid_closed(real_hardware):
    rig = real_hardware
    rig.settings(away_mode=True)
    rig.hardware.command("sensor_fault", sensor="distance", failed=True)
    rig.quiet(2.5)
    sensor = next(s for s in rig.get("sensors/latest")["items"] if s["sensor_id"] == "reed-01")
    value = sensor["quantities"]["door_open"]
    require_hardware(value["error"] is not None,
                     "Failed ultrasonic sensor is exposed as valid door state: " + str(value))


@pytest.mark.xfail(strict=True, raises=HardwareGap, reason="HW-06: Serial command lacks firmware execution deadline")
def test_serial_backlog_cannot_start_execution_after_deadline(real_hardware):
    rig = real_hardware
    rig.hardware.command("hold_commands", enabled=True)
    response = rig.submit("fan-01", "ON")
    assert response.status_code == 202
    rig.hardware.wait(lambda s: len(s["serial"]["commands"]) == 1)
    rig.outcome(response.json()["cmd_id"], "UNKNOWN")
    assert not rig.hardware.snapshot()["hal"]["fan_on"]
    rig.hardware.command("release_commands")
    rig.quiet(1)
    require_hardware(not rig.hardware.snapshot()["hal"]["fan_on"],
                     "Original command bytes delayed past execute_before still start firmware fan execution")
