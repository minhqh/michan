"""Version-one exact representations; no hashes replace content comparison."""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Never


@dataclass(frozen=True)
class UnrepresentableNumber:
    """Exact compact comparison evidence for a JSON number Decimal cannot hold."""

    text: str


def json_number(token: str) -> Decimal | UnrepresentableNumber:
    """Preserve a JSON number exactly, retaining compact evidence beyond Decimal's range."""
    try:
        return Decimal(token)
    except InvalidOperation:
        # The JSON decoder already checked the number grammar. Normalize its
        # coefficient/exponent without constructing or expanding the value.
        mantissa, exponent = token.lower().split("e")
        negative = mantissa.startswith("-")
        whole, _, fraction = mantissa.lstrip("-").partition(".")
        digits = (whole + fraction).lstrip("0")
        if not digits:
            return Decimal(0)

        coefficient = digits.rstrip("0")
        shift = len(digits) - len(coefficient) - len(fraction)
        # Work on the exponent's digits, not a machine-sized integer or float.
        with localcontext() as context:
            context.prec = len(exponent) + len(str(abs(shift))) + 2
            normalized_exponent = format(Decimal(exponent) + shift, "f")

        normalized = ("-" if negative else "") + coefficient + "e" + normalized_exponent
        try:
            return Decimal(normalized)
        except InvalidOperation:
            return UnrepresentableNumber(normalized)


def identifier(value: object, limit: int = 128) -> str:
    """Require bounded nonblank text without surrounding whitespace or control characters."""
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= limit
        or value != value.strip()
    ):
        raise ValueError("Invalid identifier")

    if any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise ValueError("Invalid identifier")

    return value


def number(value: object) -> Decimal:
    """Convert a real finite numeric input to Decimal without accepting booleans."""
    if type(value) not in (int, float, Decimal):
        raise ValueError("Number required")

    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Finite number required")

    return result


def decimal_text(value: Decimal | float) -> str:
    """Render canonical exact numeric text without expanding enormous exponents."""
    value = number(value)
    if not value:
        return "0"

    # JSON permits compact numbers with very large exponents. Expanding one
    # into billions of zeroes would exhaust memory before range validation.
    if abs(value.adjusted()) > 1024:
        sign, digits, exponent = value.as_tuple()
        coefficient = "".join(map(str, digits)).rstrip("0")
        exponent += len(digits) - len(coefficient)

        return ("-" if sign else "") + coefficient + "e" + str(exponent)

    result = format(value, "f")

    return result.rstrip("0").rstrip(".") if "." in result else result


def timestamp(value: object) -> datetime:
    """Parse a timezone-qualified RFC 3339 timestamp and normalize it to UTC."""
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value
    ):
        raise ValueError("Aware RFC3339 timestamp required")

    # datetime accepts offsets such as +01:60; RFC3339 does not.
    if value[-1] != "Z" and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError("Invalid UTC offset")

    return datetime.fromisoformat(value).astimezone(UTC)


def tagged(value: Any) -> list[Any]:
    """Encode value types explicitly so canonical equality distinguishes booleans and numbers."""
    if isinstance(value, UnrepresentableNumber):
        return ["number", value.text]

    if value is None:
        return ["null"]

    if type(value) is bool:
        return ["bool", value]

    if type(value) in (int, float, Decimal):
        d = Decimal(str(value))
        return (
            ["number", decimal_text(value)] if d.is_finite() else ["nonfinite", str(d)]
        )

    if isinstance(value, str):
        return ["string", value]

    if isinstance(value, list):
        return ["array", [tagged(v) for v in value]]

    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return ["object", [[k, tagged(value[k])] for k in sorted(value)]]

    raise ValueError("Unsupported internal value")


def canonical(value: Any) -> str:
    """Serialize exact tagged content for comparison independently of any hash."""
    return json.dumps(tagged(value), ensure_ascii=True, separators=(",", ":"))


def strict_json(value: str | bytes) -> Any:
    """Decode exact JSON numbers while rejecting duplicate keys and non-finite constants."""
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        """Build an object only when every supplied key is unique."""
        result = {}
        for key, item in items:
            if key in result:
                raise ValueError("Duplicate JSON key")

            result[key] = item

        return result

    def invalid(_: str) -> Never:
        """Reject nonstandard JSON numeric constants before semantic validation."""
        raise ValueError("Invalid JSON number")

    return json.loads(
        value,
        parse_float=json_number,
        object_pairs_hook=pairs,
        parse_constant=invalid
    )
