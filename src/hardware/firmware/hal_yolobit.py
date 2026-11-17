"""Real HAL for the Yolo:Bit (ESP32) + Yolo:Home Kit.

Only MicroPython modules are imported lazily inside :meth:`YoloBitHAL._init`
so this file remains importable on a development PC (the simulator uses
``hal_mock.MockHAL`` instead).

Wiring reference (see ``src/hardware/README.md``):

===============  ==============  =========================
Peripheral       Shield port     Yolo:Bit pins
===============  ==============  =========================
DHT20/DHT11      I2C 1           P19 SCL / P20 SDA
LCD 16x2         I2C 2           P19 SCL / P20 SDA (0x21)
LDR              P1              P1 (ADC)
Ultrasonic       P2/P12          TRIG P2, ECHO P12
Fan motor        P10             P10 PWM
Servo SG90       P16 (S1)        P16 PWM 50 Hz
4x NeoPixel      P14             P14
Buzzer           on-board        on-board buzzer
===============  ==============  =========================
"""

try:  # pragma: no cover - MicroPython fallback import style
    from .hal_base import HALBase, HALError
    from . import config
except ImportError:  # pragma: no cover
    from hal_base import HALBase, HALError
    import config


class YoloBitHAL(HALBase):
    def __init__(self):
        self._init()

    # ------------------------------------------------------------------
    # Hardware bootstrap
    # ------------------------------------------------------------------
    def _init(self):  # pragma: no cover - requires real hardware
        try:
            import machine  # noqa: F401
            import time  # noqa: F401
        except ImportError as exc:
            raise HALError("MicroPython machine module is not available") from exc

        self._machine = machine
        self._time = time

        # I2C buses.  Yolo:Bit uses 400 kHz on both Home Kit I2C ports.
        self._i2c_dht = machine.I2C(
            config.DHT_I2C_ID,
            scl=machine.Pin(config.I2C_SCL_PIN),
            sda=machine.Pin(config.I2C_SDA_PIN),
            freq=400000,
        )
        self._i2c_lcd = machine.I2C(
            config.LCD_I2C_ID,
            scl=machine.Pin(config.I2C_SCL_PIN),
            sda=machine.Pin(config.I2C_SDA_PIN),
            freq=400000,
        )

        self._init_dht()
        self._init_lcd()
        self._init_outputs()

    def _init_dht(self):  # pragma: no cover
        try:
            from dht20 import DHT20

            self._dht = DHT20(self._i2c_dht)
            self._dht_kind = "dht20"
            return
        except ImportError:
            pass
        try:
            from dht import DHT11

            self._dht = DHT11(self._machine.Pin(config.I2C_SDA_PIN))
            self._dht_kind = "dht11"
            return
        except ImportError:
            pass
        self._dht = None
        self._dht_kind = None

    def _init_lcd(self):  # pragma: no cover
        self._lcd = None
        for module_name, class_name in (
            ("lcd1602", "LCD1602"),
            ("lcd_i2c", "LCD"),
        ):
            try:
                module = __import__(module_name, None, None, [class_name])
                factory = getattr(module, class_name)
            except (ImportError, AttributeError):
                continue
            try:
                self._lcd = factory(
                    self._i2c_lcd,
                    config.LCD_I2C_ADDR,
                    config.LCD_COLS,
                    config.LCD_ROWS,
                )
            except TypeError:
                try:
                    self._lcd = factory(self._i2c_lcd, config.LCD_I2C_ADDR)
                except Exception:  # noqa: BLE001
                    self._lcd = None
            if self._lcd is not None:
                break
        if self._lcd is None:
            raise HALError("LCD1602 driver not found on the MicroPython image")

    def _init_outputs(self):  # pragma: no cover
        machine = self._machine
        self._fan = machine.PWM(machine.Pin(config.FAN_PWM_PIN), freq=1000)
        self._servo = machine.PWM(
            machine.Pin(config.SERVO_PWM_PIN), freq=config.SERVO_FREQUENCY
        )
        try:
            import neopixel

            self._pixels = neopixel.NeoPixel(
                machine.Pin(config.NEOPIXEL_PIN), config.NEOPIXEL_COUNT
            )
        except (ImportError, Exception):  # noqa: BLE001
            self._pixels = None

        self._adc = machine.ADC(machine.Pin(config.LDR_PIN))
        try:
            self._adc.atten(machine.ADC.ATTN_11DB)
        except (AttributeError, Exception):  # noqa: BLE001
            pass

        self._trig = machine.Pin(config.ULTRASONIC_TRIG_PIN, machine.Pin.OUT)
        self._echo = machine.Pin(config.ULTRASONIC_ECHO_PIN, machine.Pin.IN)
        self._time_pulse_us = machine.time_pulse_us

        self._buzzer = None
        try:
            from yolobit import buzzer  # Yolo:Bit built-in buzzer object

            self._buzzer = buzzer
        except (ImportError, Exception):  # noqa: BLE001
            try:
                self._buzzer = machine.PWM(machine.Pin(4), freq=2000)
            except Exception:  # noqa: BLE001
                self._buzzer = None

    # ------------------------------------------------------------------
    # Sensors
    # ------------------------------------------------------------------
    def read_dht(self):  # pragma: no cover
        if self._dht is None:
            return config.SENSOR_ERROR, config.SENSOR_ERROR, False
        try:
            if self._dht_kind == "dht20":
                self._dht.measure()
                return float(self._dht.temperature), float(self._dht.humidity), True
            self._dht.measure()
            return float(self._dht.temperature()), float(self._dht.humidity()), True
        except Exception:  # noqa: BLE001
            return config.SENSOR_ERROR, config.SENSOR_ERROR, False

    def read_light(self):  # pragma: no cover
        try:
            if hasattr(self._adc, "read_u16"):
                raw = self._adc.read_u16()
                # ESP32 ADC is 0..65535; the wire contract is 0..1023.
                return int(raw * 1023 / 65535), True
            raw = self._adc.read()
            # Some ports return 0..4095, others already 0..1023.
            if raw > 1023:
                raw = int(raw * 1023 / 4095)
            return int(max(0, min(1023, raw))), True
        except Exception:  # noqa: BLE001
            return config.LDR_ERROR, False

    def read_distance_cm(self):  # pragma: no cover
        try:
            self._trig.value(0)
            self._time.sleep_us(2)
            self._trig.value(1)
            self._time.sleep_us(10)
            self._trig.value(0)
            duration = self._time_pulse_us(
                self._echo, 1, config.ULTRASONIC_TIMEOUT_US
            )
            if duration < 0:
                return None
            return round(duration / 58.0, 1)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------
    # Actuators
    # ------------------------------------------------------------------
    def set_fan(self, on):  # pragma: no cover
        duty = config.FAN_ON_DUTY if on else config.FAN_OFF_DUTY
        try:
            if hasattr(self._fan, "duty_u16"):
                self._fan.duty_u16(int(duty * 65535))
            else:
                self._fan.duty(int(duty * 1023))
        except Exception as exc:  # noqa: BLE001
            raise HALError("fan PWM failure") from exc

    def set_servo_open(self, is_open):  # pragma: no cover
        angle = config.SERVO_OPEN_ANGLE if is_open else config.SERVO_CLOSED_ANGLE
        # 50 Hz, 0.5 ms .. 2.5 ms pulse over a 20 ms period.
        pulse_ms = 0.5 + (float(angle) / 90.0) * 2.0
        try:
            if hasattr(self._servo, "duty_u16"):
                self._servo.duty_u16(int(pulse_ms / 20.0 * 65535))
            else:
                self._servo.duty(int(pulse_ms / 20.0 * 1023))
        except Exception as exc:  # noqa: BLE001
            raise HALError("servo PWM failure") from exc

    def set_led_color(self, rgb):  # pragma: no cover
        if self._pixels is None:
            raise HALError("NeoPixel driver unavailable")
        try:
            for index in range(config.NEOPIXEL_COUNT):
                self._pixels[index] = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
            self._pixels.write()
        except Exception as exc:  # noqa: BLE001
            raise HALError("NeoPixel write failure") from exc

    def set_buzzer(self, on):  # pragma: no cover
        if self._buzzer is None:
            raise HALError("buzzer unavailable")
        try:
            if hasattr(self._buzzer, "tone"):
                if on:
                    self._buzzer.tone(2200, 200)
                else:
                    self._buzzer.stop()
            elif on:
                self._buzzer.freq(2200)
                if hasattr(self._buzzer, "duty_u16"):
                    self._buzzer.duty_u16(32768)
                else:
                    self._buzzer.duty(512)
            else:
                if hasattr(self._buzzer, "duty_u16"):
                    self._buzzer.duty_u16(0)
                else:
                    self._buzzer.duty(0)
        except Exception as exc:  # noqa: BLE001
            raise HALError("buzzer failure") from exc

    def display(self, line1, line2):  # pragma: no cover
        line1 = str(line1)[: config.LCD_COLS].ljust(config.LCD_COLS)
        line2 = str(line2)[: config.LCD_COLS].ljust(config.LCD_COLS)
        try:
            if hasattr(self._lcd, "clear"):
                self._lcd.clear()
            self._lcd.putstr(line1)
            self._lcd.move_to(0, 1) if hasattr(self._lcd, "move_to") else None
            self._lcd.putstr(line2)
        except Exception as exc:  # noqa: BLE001
            raise HALError("LCD write failure") from exc

    # ------------------------------------------------------------------
    # Time
    # ------------------------------------------------------------------
    def now_ms(self):  # pragma: no cover
        return int(self._time.ticks_ms())

    def sleep_ms(self, milliseconds):  # pragma: no cover
        self._time.sleep_ms(int(milliseconds))
