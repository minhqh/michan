"""Hardware abstraction layer shared by the real board and the simulator."""


class HALError(Exception):
    """Raised when an actuator or sensor can not be driven safely."""


class HALBase:
    """Minimal interface implemented by ``hal_yolobit`` and ``hal_mock``.

    Sensor reads never raise for a faulty sensor: they return an explicit
    ``ok=False`` flag (and the contract error markers ``-999`` / ``-1``).
    Actuator writes raise :class:`HALError` when the GPIO/PWM operation fails.
    """

    # -- sensors ---------------------------------------------------------
    def read_dht(self):
        """Return ``(temperature_c, humidity_pct, ok)``."""
        raise NotImplementedError

    def read_light(self):
        """Return ``(raw_adc_0_1023, ok)``."""
        raise NotImplementedError

    def read_distance_cm(self):
        """Return distance in centimetres, or ``None`` on sensor timeout."""
        raise NotImplementedError

    # -- actuators -------------------------------------------------------
    def set_fan(self, on):
        raise NotImplementedError

    def set_servo_open(self, is_open):
        raise NotImplementedError

    def set_led_color(self, rgb):
        raise NotImplementedError

    def set_buzzer(self, on):
        raise NotImplementedError

    def display(self, line1, line2):
        raise NotImplementedError

    # -- time ------------------------------------------------------------
    def now_ms(self):
        raise NotImplementedError

    def sleep_ms(self, milliseconds):
        raise NotImplementedError
