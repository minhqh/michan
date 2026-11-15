"""Wire v1 adapter. Exact telemetry values remain owned by ingestion 002."""
import json
from datetime import datetime
from typing import Any

from michan_backend.common.clock import utc_rfc3339
from michan_backend.dashboard.canonical import identifier, strict_json
from michan_backend.dashboard.schemas import IngestionResult

SUBPROTOCOL = "michan.gateway.v1"
SUBPROTOCOL_V2 = "michan.gateway.v2"
SUBPROTOCOL_V3 = "michan.gateway.v3"
CAPABILITIES = ["durable-command-v1", "source-order-v1", "override-sync-v1", "led-alert-v1"]
MAX_BYTES = 16384


class ProtocolError(Exception):
    """Safe protocol code paired with the appropriate WebSocket close status."""
    def __init__(self, code: str, close: int = 1008) -> None:
        """Retain the safe wire error code and WebSocket close status."""
        self.code, self.close = code, close


def parse(text: str) -> dict[str, Any]:
    """Decode a bounded strict JSON object, retaining exact telemetry numbers."""
    try:
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise ProtocolError("MESSAGE_TOO_LARGE", 1009)

        value = strict_json(text)
    except (ValueError, UnicodeError, RecursionError):
        raise ProtocolError("INVALID_JSON", 1007) from None

    if type(value) is not dict:
        raise ProtocolError("INVALID_ENVELOPE")

    return value


def validate_direction(value: dict[str, Any], gateway_id: str, version: int = 1) -> None:
    """Require the negotiated version, configured Gateway and an allowed inbound shape."""
    if type(value.get("schema_version")) is not int or value["schema_version"] != version:
        raise ProtocolError("UNSUPPORTED_VERSION")

    allowed = {"telemetry.event", "settings.applied", "heartbeat.response"}
    if version == 3:
        allowed.add("alarm.applied")

    if version in {2, 3}:
        from michan_backend.commands.wire import INPUTS
        allowed |= set(INPUTS)

    if not isinstance(value.get("type"), str) or value["type"] not in allowed:
        raise ProtocolError("UNSUPPORTED_TYPE")

    if value.get("gateway_id") != gateway_id:
        raise ProtocolError("GATEWAY_MISMATCH")

    if value["type"] == "alarm.applied" and (
        set(value) != {
            "type", "schema_version", "gateway_id", "version", "delivery_status"
        }
        or type(value["version"]) is not int
        or not 1 <= value["version"] <= 9223372036854775807
        or not isinstance(value["delivery_status"], str)
        or value["delivery_status"] not in {"SIMULATED", "UNSUPPORTED", "UNKNOWN"}
    ):
        raise ProtocolError("INVALID_ENVELOPE")

    if version in {2, 3} and value["type"] in INPUTS:
        from pydantic import ValidationError
        try:
            if version == 2 and isinstance(value.get("evidence"), dict) and value["evidence"].get("stored_manual_override_until") is None:
                raise ValueError("v2 requires a lock deadline")

            INPUTS[value["type"]].model_validate(dict(value, schema_version=2))
        except (ValidationError, ValueError):
            raise ProtocolError("INVALID_ENVELOPE") from None


def error(code: str, retry: bool = False) -> dict[str, Any]:
    """Build a safe protocol-error envelope with an optional bounded retry hint."""
    value = {"type": "protocol.error", "schema_version": 1, "code": code}
    if retry:
        value["retry_after_seconds"] = 10

    return value


def telemetry_result(value: dict[str, Any], result: IngestionResult, gateway_id: str) -> dict[str, Any]:
    """Correlate a telemetry disposition by event ID or emit an uncorrelated protocol error."""
    disposition = result["disposition"]
    try:
        event_id = identifier(value.get("event_id"), 128)
        if value.get("gateway_id") != gateway_id:
            raise ValueError()
    except ValueError:
        return error(
            disposition,
            disposition in {"RATE_LIMITED", "BACKPRESSURE", "STORAGE_UNAVAILABLE"}
        )

    wire = {
        "type": "telemetry.result",
        "schema_version": 1,
        "gateway_id": gateway_id,
        "event_id": event_id,
        **result
    }
    if disposition in {"RATE_LIMITED", "BACKPRESSURE", "STORAGE_UNAVAILABLE"}:
        wire["retry_after_seconds"] = 10

    return wire


def encode(value: dict[str, Any]) -> str:
    """Serialize an outbound envelope and enforce the encoded UTF-8 frame-size limit."""
    def default(item: object) -> str:
        """Serialize datetime values as UTC and reject unsupported outbound objects."""
        if isinstance(item, datetime):
            return utc_rfc3339(item)

        raise TypeError("Unsupported outbound value")

    result = json.dumps(
        value,
        default=default,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False
    )
    if len(result.encode("utf-8")) > MAX_BYTES:
        raise ProtocolError("MESSAGE_TOO_LARGE", 1009)

    return result
