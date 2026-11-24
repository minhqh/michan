from datetime import timedelta

import pytest

from michan_backend.common.errors import Problem
from michan_backend.dashboard.schemas import history_query


def test_defaults_and_bounds(fake_clock):
    now = fake_clock.utcnow()
    q = history_query([], now)
    assert (
        q["from"] == now - timedelta(days=1)
        and q["to"] == now
        and q["page_size"] == 100
        and q["order"] == "asc"
    )
    assert (
        history_query(
            [("from", "2020-01-01T00:00:00Z"), ("to", "2020-01-08T00:00:00Z")], now
        )["page_size"]
        == 100
    )


@pytest.mark.parametrize(
    "pairs",
    [[("page_size", s)] for s in ("0", "1001", "-1", "+1", "1.0", "1e2", "１", "")]
    + [
        [("from", "2020-01-01T00:00:00Z")],
        [("page_size", "1"), ("page_size", "2")],
        [("unknown", "x")],
        [("continuation", "x"), ("gateway_id", "x")],
        [("gateway_id", "")],
        [("order", "DESC")],
        [("order", "")],
        [("order", "asc"), ("order", "desc")],
        [("continuation", "x"), ("order", "asc")],
        [("from", "2020-01-01T00:00:00Z"), ("to", "2020-01-08T00:00:00.000001Z")],
        [("from", "2020-01-01T00:00:00Z"), ("to", "2020-01-01T00:00:00Z")],
    ],
)
def test_strict_query(pairs, fake_clock):
    with pytest.raises(Problem, match="VALIDATION_ERROR"):
        history_query(pairs, fake_clock.utcnow())
