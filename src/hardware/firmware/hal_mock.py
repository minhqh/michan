"""In-memory HAL used by the simulator and by the unit tests.

It models every peripheral of the Yolo:Home Kit: DHT20/DHT11, LDR, ultrasonic
door sensor, fan PWM, SG90 servo, four NeoPixel LEDs, 16x2 LCD and the buzzer.
"""

import time

try:  # pragma: no cover - import style differs on MicroPython
    from .hal_base import HALBase
    from . import config
except ImportError:  # pragma: no cover
    from hal_base import HALBase
    import config


class MockHAL(HALBase):
    def __init__(self, clock=None):
        self._clock = clock or time.monotonic
        self.temperature = 29.5
        self.humidity = 72.0
        self.dht_ok = True
        self.light = 450
        self.light_ok = True
        self.distance_cm = 8.0
        self.distance_ok = True

        self.fan_on = False
        self.fan_duty = 0.0
        self.servo_open = False
        self.servo_angle = config.SERVO_CLOSED_ANGLE
        self.led_color = config.LED_OFF
        self.buzzer_on = False
        self.lcd_lines = (" " * config.LCD_COLS, " " * config.LCD_COLS)

        # Observable counters/history for tests.
        self.apply_counts = {"fan-01": 0, "servo-01": 0, "led-01": 0}
        self.fan_history = []
        self.servo_history = []
        self.led_history = []
        self.buzzer_history = []
        self.lcd_history = []

    # -- test helpers ----------------------------------------------------
    def set_sensors(self, temperature=None, humidity=None, light=None, distance_cm=None):
        if temperature is not None:
            self.temperature = temperature
            self.dht_ok = True
        if humidity is not None:
            self.humidity = humidity
            self.dht_ok = True
        if light is not None:
            self.light = light
            self.light_ok = True
        if distance_cm is not None:
            self.distance_cm = distance_cm
            self.distance_ok = True

    def fail_dht(self, fail=True):
        self.dht_ok = not bool(fail)

    def fail_light(self, fail=True):
        self.light_ok = not bool(fail)

    def fail_distance(self, fail=True):
        self.distance_ok = not bool(fail)

    # -- sensors ---------------------------------------------------------
    def read_dht(self):
        if not self.dht_ok:
            return config.SENSOR_ERROR, config.SENSOR_ERROR, False
        return self.temperature, self.humidity, True

    def read_light(self):
        if not self.light_ok:
            return config.LDR_ERROR, False
        return int(max(0, min(1023, self.light))), True

    def read_distance_cm(self):
        if not self.distance_ok:
            return None
        return float(self.distance_cm)

    # -- actuators -------------------------------------------------------
    def set_fan(self, on):
        self.fan_on = bool(on)
        self.fan_duty = config.FAN_ON_DUTY if on else config.FAN_OFF_DUTY
        self.apply_counts["fan-01"] += 1
        self.fan_history.append(self.fan_on)

    def set_servo_open(self, is_open):
        self.servo_open = bool(is_open)
        self.servo_angle = (
            config.SERVO_OPEN_ANGLE if is_open else config.SERVO_CLOSED_ANGLE
        )
        self.apply_counts["servo-01"] += 1
        self.servo_history.append(self.servo_angle)

    def set_led_color(self, rgb):
        self.led_color = tuple(rgb)
        self.apply_counts["led-01"] += 1
        self.led_history.append(self.led_color)

    def set_buzzer(self, on):
        self.buzzer_on = bool(on)
        self.buzzer_history.append(self.buzzer_on)

    def display(self, line1, line2):
        line1 = str(line1)[: config.LCD_COLS].ljust(config.LCD_COLS)
        line2 = str(line2)[: config.LCD_COLS].ljust(config.LCD_COLS)
        if self.lcd_lines != (line1, line2):
            self.lcd_lines = (line1, line2)
            self.lcd_history.append(self.lcd_lines)

    # -- time ------------------------------------------------------------
    def now_ms(self):
        return int(self._clock() * 1000)

    def sleep_ms(self, milliseconds):
        # The simulator must never block its reader thread for long.
        time.sleep(min(float(milliseconds) / 1000.0, 0.01))
