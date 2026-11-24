"""Directional paging keeps the original revision fence and accepts legacy cursors."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from michan_backend.common.db import MutationGuard
from michan_backend.dashboard import models
from michan_backend.dashboard.continuation import decode, encode
from tests.auth_support import bearer, login
from tests.dashboard_support import event


def cursor_context(db_engine):
    with db_engine.connect() as connection:
        metadata = connection.execute(select(models.DashboardCatalog.__table__)).mappings().one()
        revision = connection.scalar(select(MutationGuard.revision))
    return metadata, revision


def test_legacy_cursor_continues_ascending_with_original_fence(
    dashboard, fake_clock, accounts, db_engine
):
    when = (fake_clock.utcnow() - timedelta(seconds=1)).isoformat()
    packets = [event(fake_clock, key, measured_at=when) for key in ("a", "c", "e")]
    for packet in packets:
        assert dashboard.ingest(packet)["disposition"] == "ACCEPTED"
    first = dashboard.trusted_history([("page_size", "1")], subject=accounts["home"])
    metadata, revision = cursor_context(db_engine)
    payload = decode(first["next_continuation"], metadata["cursor_key"],
                     accounts["home"], metadata["catalog_id"], revision)
    payload["v"] = 1
    del payload["order"]
    legacy = encode(payload, metadata["cursor_key"])
    assert dashboard.ingest(event(fake_clock, "b", measured_at=when, is_replay=True))["disposition"] == "ACCEPTED"
    assert dashboard.ingest(dict(packets[1], is_replay=True))["disposition"] == "DUPLICATE"
    second = dashboard.trusted_history([("continuation", legacy)], subject=accounts["home"])
    assert [row["event_id"] for row in second["items"]] == ["c"]
    assert second["query"] == first["query"]
    renewed = decode(second["next_continuation"], metadata["cursor_key"],
                     accounts["home"], metadata["catalog_id"], revision + 1)
    assert renewed["v"] == 2 and renewed["order"] == "asc"
    assert renewed["fence"] == payload["fence"]
    third = dashboard.trusted_history([("continuation", second["next_continuation"])],
                                      subject=accounts["home"])
    assert [row["event_id"] for row in third["items"]] == ["e"]
    assert third["next_continuation"] is None


@pytest.mark.parametrize("order", ["asc", "desc"])
def test_http_order_bound_cursor_and_refresh(auth_client, dashboard, fake_clock, order):
    from tests.contract.test_auth_api import validate_response

    headers = bearer(login(auth_client)["access_token"])
    now = fake_clock.utcnow()
    for key, seconds in (("early", 3), ("tie-a", 2), ("tie-b", 2), ("latest", 1)):
        assert dashboard.ingest(event(fake_clock, key, measured_at=(now - timedelta(seconds=seconds)).isoformat()))["disposition"] == "ACCEPTED"
    path = "/api/v1/sensor-logs"
    response = auth_client.get(path, params={"order": order, "page_size": 2, "sensor_id": "dht-01"}, headers=headers)
    assert response.status_code == 200
    validate_response(response, "SensorLogsResponse")
    first = response.json()
    expected = ["early", "tie-a", "tie-b", "latest"]
    if order == "desc":
        expected.reverse()
    assert [row["event_id"] for row in first["items"]] == expected[:2]
    cursor = first["next_continuation"]
    for name, value in (("order", order), ("order", "asc" if order == "desc" else "desc"),
                        ("sensor_id", "ldr-01"), ("gateway_id", "other"),
                        ("from", (now - timedelta(days=1)).isoformat()), ("page_size", 3)):
        error = auth_client.get(path, params={"continuation": cursor, name: value}, headers=headers)
        assert error.status_code == 422
    foreign = bearer(login(auth_client, "Nhà")["access_token"])
    assert auth_client.get(path, params={"continuation": cursor}, headers=foreign).status_code == 422
    for key, seconds, replay in (("newest", 0.5, False), ("backfilled", 2.5, True)):
        assert dashboard.ingest(event(fake_clock, key, measured_at=(now - timedelta(seconds=seconds)).isoformat(), is_replay=replay))["disposition"] == "ACCEPTED"
    second = auth_client.get(path, params={"continuation": cursor}, headers=headers)
    assert second.status_code == 200
    validate_response(second, "SensorLogsResponse")
    assert [row["event_id"] for row in second.json()["items"]] == expected[2:]
    assert second.json()["next_continuation"] is None
    assert auth_client.get(path, params={"continuation": cursor}, headers=headers).json() == second.json()
    fresh = auth_client.get(path, params={"order": order}, headers=headers).json()
    refreshed = ["early", "backfilled", "tie-a", "tie-b", "latest", "newest"]
    assert [row["event_id"] for row in fresh["items"]] == (refreshed if order == "asc" else refreshed[::-1])


def test_desc_uses_shared_read_budget(auth_client, auth_app, dashboard, accounts, fake_clock):
    headers = bearer(login(auth_client)["access_token"])
    fake_clock.advance(monotonic_ns=60_000_000_000)
    for _ in range(120):
        auth_app.state.abuse_control.admit("testclient", "readLatestSensors", user_id=accounts["admin"])
    response = auth_client.get("/api/v1/sensor-logs?order=desc", headers=headers)
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert response.headers["retry-after"] == "60"
