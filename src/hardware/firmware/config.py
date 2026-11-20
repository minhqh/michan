"""Pinout and runtime configuration for the Yolo:Bit Mi-chan firmware.

Values follow ``docs/HARDWARE_ARCHITECTURE_SPEC.md`` section 3.  Keep this file
dependency-free so it can be imported both by MicroPython and by the CPython
simulator.
"""

# ---------------------------------------------------------------------------
# UART / serial framing
# ---------------------------------------------------------------------------
SERIAL_BAUDRATE = 115200
SERIAL_FRAME_CRC = True

# ---------------------------------------------------------------------------
# I2C buses (Yolo:Home Kit)
# ---------------------------------------------------------------------------
I2C_SCL_PIN = 19
I2C_SDA_PIN = 20
LCD_I2C_ADDR = 0x21  # alternate addresses seen on clones: 0x27, 0x3E
LCD_COLS = 16
LCD_ROWS = 2

# DHT20 sits on I2C bus 1, the LCD on I2C bus 2.  Both use P19/P20.
DHT_I2C_ID = 1
LCD_I2C_ID = 2

# ---------------------------------------------------------------------------
# Digital / analog pins
# ---------------------------------------------------------------------------
LDR_PIN = 1
ULTRASONIC_TRIG_PIN = 2
ULTRASONIC_ECHO_PIN = 12
FAN_PWM_PIN = 10
SERVO_PWM_PIN = 16
NEOPIXEL_PIN = 14
NEOPIXEL_COUNT = 4

# ---------------------------------------------------------------------------
# Device semantics
# ---------------------------------------------------------------------------
FAN_ON_DUTY = 0.80
FAN_OFF_DUTY = 0.0
SERVO_OPEN_ANGLE = 90
SERVO_CLOSED_ANGLE = 0
SERVO_FREQUENCY = 50

LED_NORMAL_ON = (255, 240, 200)
LED_OFF = (0, 0, 0)
LED_SECURITY_A = (255, 0, 0)
LED_SECURITY_B = (0, 0, 255)
LED_DISCONNECT = (255, 140, 0)
LED_BLINK_INTERVAL_MS = 500

# Ultrasonic door sensor: <= 12 cm means closed, > 15 cm means open, the band
# in between keeps the previous state (hysteresis).  Two consecutive samples
# are required before a transition is accepted (debounce).
DOOR_CLOSED_DISTANCE_CM = 12.0
DOOR_OPEN_DISTANCE_CM = 15.0
DOOR_DEBOUNCE_SAMPLES = 2

# ---------------------------------------------------------------------------
# Sampling / telemetry
# ---------------------------------------------------------------------------
TELEMETRY_PERIOD_S = 2.0
SENSOR_SAMPLE_PERIOD_S = 0.2
TICK_PERIOD_S = 0.05
ULTRASONIC_TIMEOUT_US = 30000

# Sensor fault marker required by the backend contract.
SENSOR_ERROR = -999
LDR_ERROR = -1
DISTANCE_ERROR = -1.0

# Prompt shown by the LCD when a device is not usable.
LCD_ERR_TEMP = "T:ERR   H:ERR   "
LCD_ERR_LIGHT = "L:ERR  "
LCD_SECURITY_LINE1 = "! CANH BAO AN ! "
LCD_SECURITY_LINE2 = "CUA MO TRAI PHEP"
LCD_DISCONNECT_LINE1 = "! MAT KET NOI ! "

# ---------------------------------------------------------------------------
# Identifier / idempotency
# ---------------------------------------------------------------------------
CMD_ID_RING_SIZE = 16

# ---------------------------------------------------------------------------
# Offline automation defaults (overwritten by the gateway ``ovl`` frame).
# ---------------------------------------------------------------------------
DEFAULT_AUTOMATION_MODE = "Suggest"
DEFAULT_TEMPERATURE_THRESHOLD = 32.0
