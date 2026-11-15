import pytest

from firmware import config
from firmware.controller import FirmwareController
from firmware.hal_base import HALError
from firmware.hal_mock import MockHAL
from firmware.serial_protocol import decode_frame


def make_controller(**kwargs):
    hal = MockHAL()
    controller = FirmwareController(hal, sample_period=0.0, **kwargs)
    return hal, controller


def command(cmd_id, dev, state):
    return {"t": "cmd", "cmd_id": cmd_id, "dev": dev, "state": state}


def test_fan_command_applies_pwm_and_acks():
    hal, controller = make_controller()
    ack = controller.handle_command(command("c-fan-1", "fan-01", "ON"))
    assert ack == {
        "t": "ack",
        "cmd_id": "c-fan-1",
        "dev": "fan-01",
        "outcome": "APPLIED",
        "state": "ON",
        "err": None,
    }
    assert hal.fan_on is True
    assert hal.fan_duty == pytest.approx(config.FAN_ON_DUTY)

    controller.handle_command(command("c-fan-2", "fan-01", "OFF"))
    assert hal.fan_on is False
    assert hal.fan_duty == config.FAN_OFF_DUTY


def test_servo_and_led_commands():
    hal, controller = make_controller()
    controller.handle_command(command("c-servo-1", "servo-01", "OPEN"))
    assert hal.servo_angle == config.SERVO_OPEN_ANGLE
    controller.handle_command(command("c-servo-2", "servo-01", "CLOSED"))
    assert hal.servo_angle == config.SERVO_CLOSED_ANGLE

    controller.handle_command(command("c-led-1", "led-01", "ON"))
    assert hal.led_color == config.LED_NORMAL_ON
    controller.handle_command(command("c-led-2", "led-01", "OFF"))
    assert hal.led_color == config.LED_OFF


def test_duplicate_cmd_id_returns_original_ack_without_reapplying():
    hal, controller = make_controller()
    first = controller.handle_command(command("same-id", "fan-01", "ON"))
    second = controller.handle_command(command("same-id", "fan-01", "ON"))
    assert first == second
    assert hal.apply_counts["fan-01"] == 1


def test_invalid_command_does_not_touch_hal():
    hal, controller = make_controller()
    assert controller.handle_command(command("bad-1", "fan-01", "BROKEN"))["err"] == (
        "INVALID_COMMAND"
    )
    assert controller.handle_command(command("bad-2", "unknown", "ON"))["outcome"] == (
        "FAILED"
    )
    assert hal.apply_counts == {"fan-01": 0, "servo-01": 0, "led-01": 0}


def test_led_command_refused_while_alert_active():
    hal, controller = make_controller()
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 1,
            "led_alert": "ACTIVE",
            "reasons": ["SECURITY"],
            "sound": True,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    before = hal.apply_counts["led-01"]
    ack = controller.handle_command(command("led-blocked", "led-01", "ON"))
    assert ack["outcome"] == "FAILED"
    assert ack["err"] == "LED_ALERT_ACTIVE"
    assert hal.apply_counts["led-01"] == before


def test_hal_failure_becomes_device_failure_ack():
    class FailingHAL(MockHAL):
        def set_fan(self, on):
            raise HALError("boom")

    hal = FailingHAL()
    controller = FirmwareController(hal, sample_period=0.0)
    ack = controller.handle_command(command("fail-1", "fan-01", "ON"))
    assert ack["outcome"] == "FAILED"
    assert ack["err"] == "DEVICE_FAILURE"


def test_door_hysteresis_and_debounce():
    hal, controller = make_controller()

    controller.tick(now=0.0)
    assert controller.door_open == 0

    hal.set_sensors(distance_cm=14.0)  # hysteresis band keeps CLOSED
    controller.tick(now=0.1)
    controller.tick(now=0.2)
    assert controller.door_open == 0

    hal.set_sensors(distance_cm=16.0)  # OPEN needs two samples
    controller.tick(now=0.3)
    assert controller.door_open == 0
    controller.tick(now=0.4)
    assert controller.door_open == 1

    hal.set_sensors(distance_cm=13.0)  # band keeps OPEN
    controller.tick(now=0.5)
    controller.tick(now=0.6)
    assert controller.door_open == 1

    hal.set_sensors(distance_cm=10.0)
    controller.tick(now=0.7)
    controller.tick(now=0.8)
    assert controller.door_open == 0


def test_telemetry_frame_has_all_sensors_and_sequence():
    hal, controller = make_controller(telemetry_period=0.0)
    hal.set_sensors(temperature=31.25, humidity=66.0, light=777, distance_cm=20.0)
    frames = controller.tick(now=0.0)
    assert len(frames) == 1
    frame = decode_frame(frames[0])
    assert frame["t"] == "tel"
    assert frame["seq"] == 1
    assert frame["dht"]["temp"] == pytest.approx(31.2)
    assert frame["dht"]["hum"] == pytest.approx(66.0)
    assert frame["ldr"]["light"] == 777
    assert frame["door"]["open"] == 1
    assert frame["door"]["dist_cm"] == pytest.approx(20.0)


def test_lcd_lines_are_exactly_16_chars_and_show_state():
    hal, controller = make_controller()
    hal.set_sensors(temperature=29.5, humidity=72.0, light=450)
    controller.tick(now=0.0)
    assert hal.lcd_lines == ("T:29.5C H:72%   ", "L:0450 F:0 D:CLS")
    assert all(len(line) == config.LCD_COLS for line in hal.lcd_lines)

    controller.handle_command(command("lcd-fan", "fan-01", "ON"))
    assert hal.lcd_lines[1] == "L:0450 F:1 D:CLS"


def test_dht_failure_uses_error_lcd_line():
    hal, controller = make_controller()
    hal.fail_dht()
    controller.tick(now=0.0)
    assert hal.lcd_lines[0] == config.LCD_ERR_TEMP
    assert len(hal.lcd_lines[0]) == config.LCD_COLS


def test_security_overlay_blinks_led_and_buzzer_and_shows_lcd():
    hal, controller = make_controller()
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 1,
            "led_alert": "ACTIVE",
            "reasons": ["SECURITY"],
            "sound": True,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    controller.tick(now=0.0)
    assert hal.led_color == config.LED_SECURITY_A
    assert hal.buzzer_on is True
    assert hal.lcd_lines == (
        config.LCD_SECURITY_LINE1,
        config.LCD_SECURITY_LINE2,
    )

    controller.tick(now=0.6)
    assert hal.led_color == config.LED_SECURITY_B
    assert hal.buzzer_on is False


def test_alert_clear_does_not_restore_previous_led_colour():
    hal, controller = make_controller()
    controller.handle_command(command("led-pre", "led-01", "ON"))
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 10,
            "led_alert": "ACTIVE",
            "reasons": ["DISCONNECT"],
            "sound": False,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 11,
            "led_alert": "INACTIVE",
            "reasons": [],
            "sound": False,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    controller.tick(now=0.0)
    assert hal.led_color == config.LED_OFF


def test_disconnect_lcd_shows_temp_fan_and_door():
    hal, controller = make_controller()
    controller.tick(now=0.0)
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 9,
            "led_alert": "ACTIVE",
            "reasons": ["DISCONNECT"],
            "sound": False,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    line1, line2 = hal.lcd_lines
    assert line1 == config.LCD_DISCONNECT_LINE1
    assert line2.startswith("T:29.5")
    assert "F:0" in line2 and "D:CLS" in line2
    assert len(line1) == len(line2) == 16


def test_disconnect_overlay_blinks_amber():
    hal, controller = make_controller()
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 2,
            "led_alert": "ACTIVE",
            "reasons": ["DISCONNECT"],
            "sound": False,
            "offline_auto": False,
            "temp_threshold": 32.0,
            "fan_locked": False,
        }
    )
    controller.tick(now=0.0)
    assert hal.led_color == config.LED_DISCONNECT
    assert hal.lcd_lines[0] == config.LCD_DISCONNECT_LINE1


def test_offline_auto_turns_fan_on_above_threshold():
    hal, controller = make_controller()
    hal.set_sensors(temperature=35.0)
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 3,
            "led_alert": "INACTIVE",
            "reasons": [],
            "sound": False,
            "offline_auto": True,
            "temp_threshold": 30.0,
            "fan_locked": False,
        }
    )
    controller.tick(now=0.0)
    assert hal.fan_on is True


def test_offline_auto_respects_fan_lock():
    hal, controller = make_controller()
    hal.set_sensors(temperature=35.0)
    controller.handle_overlay(
        {
            "t": "ovl",
            "seq": 4,
            "led_alert": "INACTIVE",
            "reasons": [],
            "sound": False,
            "offline_auto": True,
            "temp_threshold": 30.0,
            "fan_locked": True,
        }
    )
    controller.tick(now=0.0)
    assert hal.fan_on is False
