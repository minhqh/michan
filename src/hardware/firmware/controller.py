"""Core Yolo:Bit firmware logic.

This module contains no MicroPython-only import: the exact same controller is
executed by ``simulator.virtual_yolobit`` in the automated tests.
"""

try:  # MicroPython / CPython package import compatibility
    from .serial_protocol import encode_frame, decode_frame
    from .hal_base import HALError
    from .timing import make_clock
    from . import config
except ImportError:  # pragma: no cover
    from serial_protocol import encode_frame, decode_frame
    from hal_base import HALError
    from timing import make_clock
    import config


DEFAULT_REASONS = []


class FirmwareController:
    """Deterministic Mi-chan firmware state machine."""

    def __init__(
        self,
        hal,
        strict_crc=True,
        telemetry_period=None,
        sample_period=None,
        clock=None,
    ):
        self.hal = hal
        self.strict_crc = bool(strict_crc)
        self.telemetry_period = (
            config.TELEMETRY_PERIOD_S if telemetry_period is None else telemetry_period
        )
        self.sample_period = (
            config.SENSOR_SAMPLE_PERIOD_S if sample_period is None else sample_period
        )
        self._clock = clock if clock is not None else make_clock()

        # Sensors.
        self.temperature = config.SENSOR_ERROR
        self.humidity = config.SENSOR_ERROR
        self.dht_ok = False
        self.light = config.LDR_ERROR
        self.light_ok = False
        self.distance_cm = config.DISTANCE_ERROR
        self.distance_ok = False
        self.door_open = None  # 0 closed, 1 open, None unknown

        # Actuators.
        self.fan_on = False
        self.servo_open = False
        self.led_on = False

        # Overlay / offline configuration received from the gateway.
        self.led_alert = "INACTIVE"
        self.reasons = list(DEFAULT_REASONS)
        self.sound = False
        self.offline_auto = False
        self.temp_threshold = config.DEFAULT_TEMPERATURE_THRESHOLD
        self.fan_locked = False

        self._telemetry_seq = 0
        self._last_telemetry_at = None
        self._last_sample_at = None
        self._door_changed = False
        self._debounce_target = None
        self._debounce_count = 0
        self._ack_ring = []  # list[(cmd_id, ack_dict)] capped at 16
        self._last_led_color = None
        self._last_buzzer_on = None
        self._last_lcd = None

    # ------------------------------------------------------------------
    # Public loop API
    # ------------------------------------------------------------------
    def tick(self, now=None):
        """Advance sampling/automation and return serial frames to transmit."""
        now = self._clock() if now is None else float(now)
        self._sample_if_due(now)
        self._apply_offline_auto()
        self._apply_led(now)
        self._apply_buzzer(now)
        self._refresh_display()

        frames = []
        due = (
            self._last_telemetry_at is None
            or (now - self._last_telemetry_at) >= self.telemetry_period
        )
        if due or self._door_changed:
            self._last_telemetry_at = now
            self._door_changed = False
            frames.append(self._build_telemetry())
        return frames

    def handle_line(self, line):
        """Decode one serial line and return the response frame(s) as bytes."""
        frame = decode_frame(line, strict_crc=self.strict_crc)
        if frame is None:
            return []
        frame_type = frame.get("t")
        if frame_type == "cmd":
            ack = self.handle_command(frame)
            return [encode_frame(ack)] if ack is not None else []
        if frame_type == "ovl":
            ack = self.handle_overlay(frame)
            return [encode_frame(ack)] if ack is not None else []
        return []

    # ------------------------------------------------------------------
    # Command handling
    # ------------------------------------------------------------------
    def handle_command(self, frame):
        cmd_id = frame.get("cmd_id")
        dev = frame.get("dev")
        state = frame.get("state")
        if not isinstance(cmd_id, str) or not cmd_id:
            return None

        # Idempotency: a repeated cmd_id returns the original ACK without
        # touching the GPIO/PWM layer again.
        previous = self._lookup_ack(cmd_id)
        if previous is not None:
            return previous

        allowed = {
            "fan-01": {"ON", "OFF"},
            "servo-01": {"OPEN", "CLOSED"},
            "led-01": {"ON", "OFF"},
        }
        if dev not in allowed or state not in allowed[dev]:
            ack = self._make_ack(cmd_id, dev, "FAILED", None, "INVALID_COMMAND")
            self._remember_ack(cmd_id, ack)
            return ack

        if dev == "led-01" and self.led_alert == "ACTIVE":
            ack = self._make_ack(cmd_id, dev, "FAILED", None, "LED_ALERT_ACTIVE")
            self._remember_ack(cmd_id, ack)
            return ack

        try:
            if dev == "fan-01":
                self.hal.set_fan(state == "ON")
                self.fan_on = state == "ON"
            elif dev == "servo-01":
                self.hal.set_servo_open(state == "OPEN")
                self.servo_open = state == "OPEN"
            else:  # led-01
                self.hal.set_led_color(
                    config.LED_NORMAL_ON if state == "ON" else config.LED_OFF
                )
                self.led_on = state == "ON"
                self._last_led_color = (
                    config.LED_NORMAL_ON if state == "ON" else config.LED_OFF
                )
        except (HALError, Exception):  # noqa: BLE001 - any HAL failure is terminal
            ack = self._make_ack(cmd_id, dev, "FAILED", None, "DEVICE_FAILURE")
            self._remember_ack(cmd_id, ack)
            return ack

        # ACK is emitted only *after* the HAL applied the GPIO/PWM change.
        ack = self._make_ack(cmd_id, dev, "APPLIED", state, None)
        self._remember_ack(cmd_id, ack)
        self._refresh_display()
        return ack

    def _lookup_ack(self, cmd_id):
        for stored_id, ack in self._ack_ring:
            if stored_id == cmd_id:
                return ack
        return None

    def _remember_ack(self, cmd_id, ack):
        self._ack_ring.append((cmd_id, ack))
        if len(self._ack_ring) > config.CMD_ID_RING_SIZE:
            del self._ack_ring[0 : len(self._ack_ring) - config.CMD_ID_RING_SIZE]

    @staticmethod
    def _make_ack(cmd_id, dev, outcome, state, err):
        return {
            "t": "ack",
            "cmd_id": cmd_id,
            "dev": dev,
            "outcome": outcome,
            "state": state,
            "err": err,
        }

    # ------------------------------------------------------------------
    # Overlay / alert handling
    # ------------------------------------------------------------------
    def handle_overlay(self, frame):
        seq = frame.get("seq")
        reasons = frame.get("reasons") or []
        if not isinstance(reasons, list):
            reasons = []
        was_active = self.led_alert == "ACTIVE"
        self.led_alert = "ACTIVE" if frame.get("led_alert") == "ACTIVE" else "INACTIVE"
        if was_active and self.led_alert == "INACTIVE":
            # Vendor rule: never restore the pre-alert colour automatically.
            self.led_on = False
        self.reasons = sorted({str(reason) for reason in reasons})
        self.sound = bool(frame.get("sound", False))
        self.offline_auto = bool(frame.get("offline_auto", False))
        self.fan_locked = bool(frame.get("fan_locked", False))
        threshold = frame.get("temp_threshold")
        if isinstance(threshold, (int, float)) and not isinstance(threshold, bool):
            self.temp_threshold = float(threshold)

        now = self._clock()
        self._apply_led(now)
        self._apply_buzzer(now)
        self._apply_offline_auto()
        self._refresh_display()
        return {"t": "ovl_ack", "seq": seq, "ok": True}

    # ------------------------------------------------------------------
    # Sensor sampling
    # ------------------------------------------------------------------
    def _sample_if_due(self, now):
        if (
            self._last_sample_at is not None
            and (now - self._last_sample_at) < self.sample_period
        ):
            return
        self._last_sample_at = now
        self._sample_once()

    def _sample_once(self):
        try:
            temp, hum, dht_ok = self.hal.read_dht()
        except Exception:  # noqa: BLE001 - a sensor bus error is a failed sample
            temp, hum, dht_ok = None, None, False
        if dht_ok:
            self.temperature = float(temp)
            self.humidity = float(hum)
            self.dht_ok = True
        else:
            self.temperature = config.SENSOR_ERROR
            self.humidity = config.SENSOR_ERROR
            self.dht_ok = False

        try:
            light, light_ok = self.hal.read_light()
        except Exception:  # noqa: BLE001
            light, light_ok = None, False
        if light_ok:
            self.light = int(light)
            self.light_ok = True
        else:
            self.light = config.LDR_ERROR
            self.light_ok = False

        try:
            distance = self.hal.read_distance_cm()
        except Exception:  # noqa: BLE001
            distance = None
        if distance is None:
            self.distance_cm = config.DISTANCE_ERROR
            self.distance_ok = False
        else:
            self.distance_cm = float(distance)
            self.distance_ok = True
            self._update_door(self.distance_cm)

    def _update_door(self, distance_cm):
        if distance_cm <= config.DOOR_CLOSED_DISTANCE_CM:
            target = 0
        elif distance_cm > config.DOOR_OPEN_DISTANCE_CM:
            target = 1
        else:
            # Hysteresis band: keep the previous state, reset debounce.
            self._debounce_target = None
            self._debounce_count = 0
            return

        if self.door_open is None:
            self.door_open = target
            self._debounce_target = None
            self._debounce_count = 0
            self._door_changed = True
            return

        if target == self.door_open:
            self._debounce_target = None
            self._debounce_count = 0
            return

        if target == self._debounce_target:
            self._debounce_count += 1
        else:
            self._debounce_target = target
            self._debounce_count = 1

        if self._debounce_count >= config.DOOR_DEBOUNCE_SAMPLES:
            self.door_open = target
            self._debounce_target = None
            self._debounce_count = 0
            self._door_changed = True

    # ------------------------------------------------------------------
    # Actuators / local automation
    # ------------------------------------------------------------------
    def _apply_offline_auto(self):
        if (
            self.offline_auto
            and self.dht_ok
            and not self.fan_locked
            and not self.fan_on
            and self.temperature >= self.temp_threshold
        ):
            try:
                self.hal.set_fan(True)
                self.fan_on = True
            except (HALError, Exception):  # noqa: BLE001
                pass

    def _apply_led(self, now):
        if self.led_alert == "ACTIVE":
            phase = int(now * 1000 / config.LED_BLINK_INTERVAL_MS) % 2
            if "SECURITY" in self.reasons:
                color = config.LED_SECURITY_A if phase == 0 else config.LED_SECURITY_B
            else:
                color = config.LED_DISCONNECT if phase == 0 else config.LED_OFF
        else:
            color = config.LED_NORMAL_ON if self.led_on else config.LED_OFF

        if color != self._last_led_color:
            try:
                self.hal.set_led_color(color)
                self._last_led_color = color
            except (HALError, Exception):  # noqa: BLE001
                pass

    def _apply_buzzer(self, now):
        desired = bool(self.sound and "SECURITY" in self.reasons)
        if desired:
            phase = int(now * 1000 / config.LED_BLINK_INTERVAL_MS) % 2
            desired = phase == 0
        if desired != self._last_buzzer_on:
            try:
                self.hal.set_buzzer(desired)
                self._last_buzzer_on = desired
            except (HALError, Exception):  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # LCD
    # ------------------------------------------------------------------
    @staticmethod
    def _fit(text):
        return str(text)[: config.LCD_COLS].ljust(config.LCD_COLS)

    def _normal_line1(self):
        if self.dht_ok:
            value = "T:%.1fC H:%.0f%%" % (self.temperature, self.humidity)
        else:
            value = config.LCD_ERR_TEMP
        return self._fit(value)

    def _normal_line2(self):
        if self.light_ok:
            light = "L:%04d" % int(self.light)
        else:
            light = "L:ERR"
        door = "OPN" if self.door_open == 1 else "CLS"
        fan = "1" if self.fan_on else "0"
        return self._fit("%s F:%s D:%s" % (light, fan, door))

    def _disconnect_line2(self):
        if self.dht_ok:
            value = "T:%.1fC F:%s D:%s" % (
                self.temperature,
                "1" if self.fan_on else "0",
                "OPN" if self.door_open == 1 else "CLS",
            )
            if len(value) > config.LCD_COLS:
                value = "T:%.1f F:%s D:%s" % (
                    self.temperature,
                    "1" if self.fan_on else "0",
                    "OPN" if self.door_open == 1 else "CLS",
                )
        else:
            value = "T:ERR  F:%s D:%s" % (
                "1" if self.fan_on else "0",
                "OPN" if self.door_open == 1 else "CLS",
            )
        return self._fit(value)

    def _refresh_display(self):
        if self.led_alert == "ACTIVE":
            if "SECURITY" in self.reasons:
                lines = (config.LCD_SECURITY_LINE1, config.LCD_SECURITY_LINE2)
            else:
                lines = (
                    config.LCD_DISCONNECT_LINE1,
                    self._disconnect_line2(),
                )
        else:
            lines = (self._normal_line1(), self._normal_line2())
        lines = (self._fit(lines[0]), self._fit(lines[1]))
        if lines != self._last_lcd:
            self._last_lcd = lines
            try:
                self.hal.display(*lines)
            except (HALError, Exception):  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def _build_telemetry(self):
        self._telemetry_seq += 1
        if self.dht_ok:
            temp = round(self.temperature, 1)
            hum = round(self.humidity, 1)
        else:
            temp = config.SENSOR_ERROR
            hum = config.SENSOR_ERROR
        door_open = 0 if self.door_open != 1 else 1
        frame = {
            "t": "tel",
            "seq": self._telemetry_seq,
            "dht": {"temp": temp, "hum": hum, "ok": bool(self.dht_ok)},
            "ldr": {
                "light": int(self.light) if self.light_ok else config.LDR_ERROR,
                "ok": bool(self.light_ok),
            },
            "door": {
                "open": door_open,
                "dist_cm": (
                    round(self.distance_cm, 1)
                    if self.distance_ok
                    else config.DISTANCE_ERROR
                ),
                "ok": bool(self.distance_ok),
            },
        }
        return encode_frame(frame, with_crc=self.strict_crc)


# Friendly alias for integrators that import the controller directly.
Controller = FirmwareController
