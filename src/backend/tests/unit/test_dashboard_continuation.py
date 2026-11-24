import pytest

from michan_backend.common.errors import Problem
from michan_backend.dashboard.continuation import decode, encode


def payload():
    return dict(
        v=1,
        subject="user",
        catalog_id="catalog",
        fence=3,
        page_size=1,
        gateway_id=None,
        sensor_id=None,
        **{"from": "2026-11-10T00:00:00Z", "to": "2026-11-11T00:00:00Z"},
        last={
            "measured_at": "2026-11-10T00:00:01Z", "gateway_id": "test-gateway", "event_id": "a"
        },
    )


def test_roundtrip_and_binding():
    p = payload()
    key = b"a" * 32
    token = encode(p, key)
    assert decode(token, key, "user", "catalog", 3) == p
    for args in [
        (token, key, "other", "catalog", 3),
        (token, key, "user", "other", 3),
        (token, b"b" * 32, "user", "catalog", 3),
        (token, key, "user", "catalog", 2),
    ]:
        with pytest.raises(Problem):
            decode(*args)


@pytest.mark.parametrize("token", ["", "x" * 8193, "a.b.c", "a=.b", "a.b", "🐱.a"])
def test_invalid_tokens(token):
    with pytest.raises(Problem):
        decode(token, b"a" * 32, "user", "catalog", 3)


@pytest.mark.parametrize(
    "changes",
    [
        {"v": True},
        {"fence": True},
        {"page_size": True},
        {"extra": 1},
        {"v": 2},
        {"fence": -1},
        {"page_size": 1001},
    ],
)
def test_signed_bad_fields(changes):
    p = payload()
    p.update(changes)
    with pytest.raises(Problem):
        decode(encode(p, b"a" * 32), b"a" * 32, "user", "catalog", 3)


@pytest.mark.parametrize("order", ["asc", "desc"])
def test_v2_direction_roundtrip_and_signature(order):
    import base64
    import json

    p = dict(payload(), v=2, order=order)
    key = b"a" * 32
    token = encode(p, key)
    assert decode(token, key, "user", "catalog", 3) == p
    _raw, mac = token.split(".")
    p["order"] = "desc" if order == "asc" else "asc"
    forged_raw = base64.urlsafe_b64encode(
        json.dumps(p, sort_keys=True, separators=(",", ":")).encode()
    ).decode().rstrip("=")
    with pytest.raises(Problem):
        decode(forged_raw + "." + mac, key, "user", "catalog", 3)


@pytest.mark.parametrize("changes", [
    {"v": 1, "order": "desc"}, {"v": 2, "order": "DESC"},
    {"v": 2, "order": None}, {"v": 2, "order": []}, {"v": 3, "order": "asc"},
])
def test_signed_cursor_rejects_invalid_version_direction(changes):
    p = dict(payload(), **changes)
    key = b"a" * 32
    with pytest.raises(Problem):
        decode(encode(p, key), key, "user", "catalog", 3)
