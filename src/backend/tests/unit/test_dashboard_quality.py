from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from michan_backend.dashboard.domain import classify, freshness

DOMAIN = {
    "quantity": "temperature",
    "minimum": Decimal(-20),
    "maximum": Decimal(80),
    "numeric_kind": "number",
}


@pytest.mark.parametrize(
    "values,quality,reason",
    [
        ({}, "MISSING", "MISSING"),
        ({"temperature": None}, "INVALID", "NULL_VALUE"),
        ({"temperature": True}, "INVALID", "WRONG_TYPE"),
        ({"temperature": "2"}, "INVALID", "WRONG_TYPE"),
        ({"temperature": float("nan")}, "INVALID", "NON_FINITE"),
        ({"temperature": 81}, "INVALID", "OUT_OF_RANGE"),
        ({"temperature": -20}, "VALID", None),
        ({"temperature": 80}, "VALID", None),
    ],
)
def test_classification(values, quality, reason):
    result = classify(values, DOMAIN)
    assert (result["quality"], result["reason"]) == (quality, reason)


@pytest.mark.parametrize(
    "microseconds,expected",
    [
        (-2000001, "UNKNOWN"),
        (-2000000, "FRESH"),
        (-1999999, "FRESH"),
        (0, "FRESH"),
        (29999999, "FRESH"),
        (30000000, "FRESH"),
        (30000001, "STALE"),
    ],
)
def test_exact_freshness_boundaries(microseconds, expected):
    now = datetime(2026, 11, 11, tzinfo=UTC)
    assert freshness(now - timedelta(microseconds=microseconds), now, 30)[0] == expected


@pytest.mark.parametrize("threshold", [1, 30, 3600])
def test_threshold_exact_and_one_microsecond(threshold):
    now = datetime(2026, 11, 11, tzinfo=UTC)
    for delta, expected in [(-1, "FRESH"), (0, "FRESH"), (1, "STALE")]:
        assert (
            freshness(
                now - timedelta(seconds=threshold, microseconds=delta), now, threshold
            )[0]
            == expected
        )
    assert freshness(None, now, threshold) == ("NO_DATA", None)


@pytest.mark.parametrize(
    "value,reason",
    [
        (0, None),
        (1023, None),
        (0.5, "NON_INTEGER"),
        (-1, "OUT_OF_RANGE"),
        (1024, "OUT_OF_RANGE"),
        (False, "WRONG_TYPE"),
        (float("inf"), "NON_FINITE"),
    ],
)
def test_integer_domain(value, reason):
    result = classify(
        {"light": value},
        {
            "quantity": "light",
            "minimum": Decimal(0),
            "maximum": Decimal(1023),
            "numeric_kind": "integer",
        },
    )
    assert result["reason"] == reason
