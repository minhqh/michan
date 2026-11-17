"""Gateway configuration (environment driven, no secrets in logs)."""

import os
from dataclasses import dataclass, field


def _env_float(name, default):
    value = os.environ.get(name)
    if value is None or value == "":
        return float(default)
    try:
        return float(value)
    except ValueError:
        return float(default)


def _env_int(name, default):
    value = os.environ.get(name)
    if value is None or value == "":
        return int(default)
    try:
        return int(value)
    except ValueError:
        return int(default)


@dataclass
class GatewayConfig:
    ws_url: str = "ws://127.0.0.1:8000/ws/v1/gateway"
    gateway_id: str = "gateway-01"
    credential: str = field(default="", repr=False)
    subprotocol: str = "michan.gateway.v3"
    serial_port: str = "/dev/ttyUSB0"
    baudrate: int = 115200
    db_path: str = "ledger.db"
    strict_crc: bool = True

    handshake_timeout: float = 5.0
    heartbeat_timeout: float = 60.0
    connect_timeout: float = 5.0
    send_timeout: float = 5.0
    reconnect_max_seconds: float = 30.0
    reconnect_reset_after: float = 60.0

    telemetry_rate_per_s: float = 10.0
    control_rate_per_s: float = 20.0
    telemetry_inflight: int = 32
    telemetry_retry_interval: float = 10.0
    telemetry_retry_floor: float = 10.0
    telemetry_buffer_capacity: int = 5000

    serial_ack_timeout: float = 3.0
    clock_uncertainty_seconds: float = 0.5
    clock_trusted: bool = True

    led_refresh_interval: float = 4.0
    alarm_repeat_interval: float = 1.0
    control_queue_max: int = 64

    @property
    def clock_status(self):
        return "TRUSTED" if self.clock_trusted else "UNTRUSTED"

    @classmethod
    def from_env(cls, **overrides):
        config = cls(
            ws_url=os.environ.get("MICHAN_WS_URL")
            or os.environ.get("GATEWAY_WS_URL")
            or "ws://127.0.0.1:8000/ws/v1/gateway",
            gateway_id=os.environ.get("GATEWAY_ID")
            or os.environ.get("MICHAN_GATEWAY_ID")
            or "gateway-01",
            credential=os.environ.get("GATEWAY_CREDENTIAL")
            or os.environ.get("MICHAN_GATEWAY_CREDENTIAL")
            or "",
            serial_port=os.environ.get("MICHAN_SERIAL_PORT")
            or os.environ.get("SERIAL_PORT")
            or "/dev/ttyUSB0",
            baudrate=_env_int(
                "MICHAN_SERIAL_BAUD",
                _env_int("SERIAL_BAUDRATE", 115200),
            ),
            db_path=os.environ.get("MICHAN_GATEWAY_DB")
            or os.environ.get("MICHAN_DB_PATH")
            or os.environ.get("GATEWAY_DB")
            or "ledger.db",
            strict_crc=os.environ.get("MICHAN_STRICT_CRC", "true").lower()
            not in ("false", "0", "no"),
            handshake_timeout=_env_float("MICHAN_HANDSHAKE_TIMEOUT", 5.0),
            heartbeat_timeout=_env_float("MICHAN_HEARTBEAT_TIMEOUT", 60.0),
            connect_timeout=_env_float("MICHAN_CONNECT_TIMEOUT", 5.0),
            send_timeout=_env_float("MICHAN_SEND_TIMEOUT", 5.0),
            reconnect_max_seconds=_env_float(
                "MICHAN_RECONNECT_MAX", 30.0
            ),
            reconnect_reset_after=_env_float(
                "MICHAN_RECONNECT_RESET_AFTER", 60.0
            ),
            telemetry_rate_per_s=_env_float("MICHAN_TELEMETRY_RATE", 10.0),
            control_rate_per_s=_env_float("MICHAN_CONTROL_RATE", 20.0),
            telemetry_inflight=_env_int("MICHAN_TELEMETRY_INFLIGHT", 32),
            telemetry_retry_interval=_env_float(
                "MICHAN_TELEMETRY_RETRY", 10.0
            ),
            telemetry_retry_floor=_env_float(
                "MICHAN_TELEMETRY_RETRY_FLOOR", 10.0
            ),
            telemetry_buffer_capacity=_env_int(
                "MICHAN_TELEMETRY_BUFFER", 5000
            ),
            serial_ack_timeout=_env_float(
                "MICHAN_SERIAL_ACK_TIMEOUT", 3.0
            ),
            clock_uncertainty_seconds=_env_float(
                "MICHAN_CLOCK_UNCERTAINTY", 0.5
            ),
            clock_trusted=os.environ.get("MICHAN_CLOCK_TRUSTED", "true").lower()
            not in ("false", "0", "no"),
            led_refresh_interval=_env_float("MICHAN_LED_REFRESH", 4.0),
            alarm_repeat_interval=_env_float("MICHAN_ALARM_REPEAT", 1.0),
            control_queue_max=_env_int("MICHAN_CONTROL_QUEUE_MAX", 64),
        )
        for key, value in overrides.items():
            if hasattr(config, key):
                setattr(config, key, value)
        return config
