"""Pure dashboard observation, quantity and freshness rules; no persistence."""

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from michan_backend.common.db import DataIntegrityError

from .canonical import UnrepresentableNumber, decimal_text, identifier, number
from .schemas import ClassifiedQuantity, QuantityDomain


def aware(value: datetime) -> datetime:
    """Require a timezone-aware datetime without changing its value."""
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("Aware datetime required")

    return value


def validate_observation(value: Mapping[str, Any], device: Mapping[str, Any]) -> None:
    """Check device-state, source-order and timestamp semantics for an observation."""
    if set(value) - {"observed_time_source"} != {
        "device_id",
        "state",
        "observed_at",
        "last_command_id",
        "manual_override_until",
        "source_revision",
        "source_kind",
    }:
        raise ValueError("Invalid observation")

    if (
        type(value["source_revision"]) is not int
        or not 0 <= value["source_revision"] <= 2**63 - 1
    ):
        raise ValueError("Invalid source revision")

    if value["source_kind"] not in {"DRAFT_MOCK", "FUTURE_VERIFIED", "COMMAND_ACK"}:
        raise ValueError("Unknown source kind")

    if value.get("observed_time_source", "LEGACY") not in {
        "LEGACY",
        "SOURCE_APPLIED",
        "BACKEND_RECEIVED"
    }:
        raise ValueError("Unknown observation time source")

    if value["state"] not in (
        {"OPEN", "CLOSED"} if device["type"] == "SERVO" else {"ON", "OFF"}
    ):
        raise ValueError("Invalid state")

    aware(value["observed_at"])
    if value["manual_override_until"] is not None:
        aware(value["manual_override_until"])

    if value["last_command_id"] is not None:
        identifier(value["last_command_id"])


def freshness(
    measured: datetime | None,
    evaluated: datetime,
    max_age: int
) -> tuple[str, str | None]:
    """Classify sample age and future-clock anomalies relative to one evaluation time."""
    if measured is None:
        return "NO_DATA", None

    age = evaluated - measured
    if age < -timedelta(seconds=2):
        return "UNKNOWN", "FUTURE_CLOCK_ANOMALY"

    return ("STALE" if age > timedelta(seconds=max_age) else "FRESH"), None


def classify(
    values: Mapping[str, object],
    domain: QuantityDomain
) -> ClassifiedQuantity:
    """Convert a sensor quantity to exact storage text or a specific quality failure."""
    key = domain["quantity"]
    reason, value = None, None
    if key not in values:
        reason = "MISSING"
    elif values[key] is None:
        reason = "NULL_VALUE"
    elif isinstance(values[key], UnrepresentableNumber):
        reason = "OUT_OF_RANGE"
    elif type(values[key]) not in (int, float, Decimal):
        reason = "WRONG_TYPE"
    else:
        try:
            numeric = number(values[key])
        except ValueError:
            reason = "NON_FINITE"
        else:
            # DHT11 reserves -999 for a failed reading, even if deployer bounds
            # include it. Temperature and humidity belong exclusively to DHT11.
            if (key in {"temperature", "humidity"} and numeric == -999) or not (
                domain["minimum"] <= numeric <= domain["maximum"]
            ):
                reason = "OUT_OF_RANGE"
            elif (
                domain["numeric_kind"] == "integer"
                and numeric != numeric.to_integral_value()
            ):
                reason = "NON_INTEGER"
            else:
                value = decimal_text(numeric)

    return {
        "quantity": key,
        "value_text": value,
        "quality": "VALID"
        if reason is None
        else "MISSING"
        if reason == "MISSING"
        else "INVALID",
        "reason": reason,
    }


def validate_quantity(row: Mapping[str, Any], domain: QuantityDomain) -> Decimal | None:
    """Validate persisted quality/value semantics and recover the exact numeric value."""
    try:
        if row["quality"] == "VALID":
            value = Decimal(row["value_text"])
            if (
                decimal_text(value) != row["value_text"]
                or classify({domain["quantity"]: value}, domain)["quality"] != "VALID"
                or row["reason"] is not None
            ):
                raise ValueError

            return value

        if row["value_text"] is not None or row["quality"] not in {
            "MISSING",
            "INVALID",
        }:
            raise ValueError

        if (
            row["quality"] == "MISSING"
            and row["reason"] != "MISSING"
            or row["quality"] == "INVALID"
            and row["reason"]
            not in {
                "NULL_VALUE",
                "WRONG_TYPE",
                "NON_FINITE",
                "OUT_OF_RANGE",
                "NON_INTEGER",
            }
        ):
            raise ValueError
    except ValueError, TypeError, ArithmeticError:
        raise DataIntegrityError() from None

    return None
