from datetime import UTC, datetime
from decimal import Decimal

import pytest

from michan_backend.dashboard.canonical import (
    canonical,
    decimal_text,
    identifier,
    timestamp,
)


@pytest.mark.parametrize(
    "value", ["", " a", "a ", "a\n", "x\x00y", "\ud800", "x" * 129]
)
def test_invalid_ids(value):
    with pytest.raises(ValueError):
        identifier(value)


def test_ids_case_and_precision():
    assert (
        decimal_text(Decimal("100e9999999"))
        == decimal_text(Decimal("1e10000001"))
        == "1e10000001"
    )
    assert identifier("éA") == "éA"
    assert identifier("x" * 128) == "x" * 128
    assert decimal_text(Decimal("25.000")) == "25"
    assert decimal_text(Decimal("-0")) == "0"
    assert (
        decimal_text(Decimal("1.12345678901234567890123456789"))
        == "1.12345678901234567890123456789"
    )


def test_canonical_tags_and_order():
    assert canonical({"x": 25}) == canonical({"x": Decimal("25.0")})
    assert canonical({"a": 1, "b": 2}) == canonical({"b": 2, "a": 1})
    pairs = [
        ({}, {"x": None}),
        ({"x": True}, {"x": 1}),
        ({"x": "25"}, {"x": 25}),
        ({"x": -999}, {"x": -998}),
        ([1, 2], [2, 1]),
        (float("nan"), float("inf")),
    ]
    for left, right in pairs:
        assert canonical(left) != canonical(right)


@pytest.mark.parametrize(
    "value",
    [
        "2026-11-11T03:00:00",
        "2026-11-11T03:00:00.1234567Z",
        "bad",
        "2026-02-30T00:00:00Z",
    ],
)
def test_timestamp_rejects_invalid(value):
    with pytest.raises(ValueError):
        timestamp(value)


def test_same_instant_and_original_precision():
    assert timestamp("2026-11-11T10:00:00+07:00") == datetime(
        2026, 11, 11, 3, tzinfo=UTC
    )
    assert timestamp("2026-11-11T03:00:00.000001Z").microsecond == 1


def test_json_number_renderer_is_local_and_exact():
    import json

    from michan_backend.dashboard.responses import DashboardResponse

    value = Decimal("25.12345678901234567890123456789")
    response = DashboardResponse({"value": value, "missing": None, "text": '"literal"'})
    assert json.loads(response.body, parse_float=Decimal) == {
        "value": value,
        "missing": None,
        "text": '"literal"',
    }
    with pytest.raises(ValueError):
        DashboardResponse({"value": Decimal("NaN")})


def test_gateway_limits_and_safe_difference_roots():
    from michan_backend.dashboard.ingestion import differences

    assert identifier("a" * 64, 64) == "a" * 64
    with pytest.raises(ValueError):
        identifier("a" * 65, 64)
    old = {
        "sensor_id": "s",
        "measured_at": "t",
        "measurements": {"temperature": {"arbitrary-secret": 1}},
    }
    new = {
        "sensor_id": "s",
        "measured_at": "t",
        "measurements": {"temperature": {"arbitrary-secret": 2}},
    }
    assert differences(canonical(old), canonical(new)) == ["measurements.temperature"]


@pytest.mark.parametrize(
    "left,right",
    [
        ("1e99999999999999999999", "10e99999999999999999998"),
        ("-1.20e-99999999999999999999", "-12e-100000000000000000000"),
        ("0e99999999999999999999", "-0.0"),
        ("1e" + "9" * 5000, "1.0e" + "9" * 5000),
    ],
    ids=["large-positive", "large-negative", "zero", "long-exponent"],
)
def test_json_number_extreme_exponents_have_compact_exact_identity(left, right):
    from michan_backend.dashboard.canonical import strict_json

    actual = canonical(strict_json(left))
    assert actual == canonical(strict_json(right))
    assert len(actual) <= len(left) + 20
