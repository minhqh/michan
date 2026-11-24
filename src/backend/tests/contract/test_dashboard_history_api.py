from datetime import timedelta

import pytest

from tests.auth_support import bearer, login
from tests.dashboard_support import event


@pytest.mark.parametrize(
    "params,fields",
    [
        ({"page_size": "1001"}, {"page_size"}),
        ({"from": "private-invalid-time", "to": "2026-11-10T00:00:00Z"}, {"from"}),
        ({"from": "2026-11-09T00:00:00Z", "to": "private-invalid-time"}, {"to"}),
        ({"from": "2026-11-09T00:00:00Z"}, {"to"}),
        ({"to": "2026-11-10T00:00:00Z"}, {"from"}),
        (
            {"from": "2026-11-10T00:00:00Z", "to": "2026-11-09T00:00:00Z"},
            {"from", "to"},
        ),
        (
            {"from": "2026-11-01T00:00:00Z", "to": "2026-11-10T00:00:00Z"},
            {"from", "to"},
        ),
        ({"sensor_id": " private-id"}, {"sensor_id"}),
        ({"gateway_id": " private-id"}, {"gateway_id"}),
        ({"continuation": "private-token", "page_size": "1"}, {"continuation"}),
        ({"private-parameter": "private-value"}, {"query"}),
    ],
)
def test_history_validation_identifies_public_fields(
    auth_client,
    auth_app,
    dashboard,
    accounts,
    params,
    fields,
):
    from tests.contract.test_auth_api import validate_response

    origin = {"Origin": "http://localhost:5173"}
    assert (
        auth_client.get(
            "/api/v1/sensor-logs", params=params, headers=origin
        ).status_code
        == 401
    )
    headers = {**origin, **bearer(login(auth_client)["access_token"])}
    budget = ("reads", accounts["admin"])
    before = len(auth_app.state.abuse_control.snapshot().get(budget, ()))
    response = auth_client.get("/api/v1/sensor-logs", params=params, headers=headers)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert {error["field"] for error in response.json()["errors"]} == fields
    validate_response(response, "Problem")
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["access-control-allow-origin"] == origin["Origin"]
    assert "private-" not in response.text
    assert len(auth_app.state.abuse_control.snapshot()[budget]) == before + 1


@pytest.mark.parametrize("page_size", [1, 2, 100])
def test_history_mixed_timestamp_encodings_use_instant_order(
    auth_client,
    dashboard,
    fake_clock,
    db_engine,
    page_size,
):
    from sqlalchemy import text

    from tests.dashboard_support import dashboard_state

    encodings = {
        "before": "2026-11-09 23:59:59.999999",
        "A": "2026-11-10 00:00:00",
        "B": "2026-11-10 00:00:00",
        "C": "2026-11-10T00:00:00.000000",
        "D": "2026-11-10 00:00:00.000001",
        "E": "2026-11-10 00:00:00.1",
        "F": "2026-11-10 00:00:00.100000",
        "to-seconds": "2026-11-10 00:00:01",
        "to-fraction": "2026-11-10 00:00:01.000000",
    }
    for key, stored in encodings.items():
        assert (
            dashboard.ingest(
                event(
                    fake_clock,
                    key,
                    measured_at=stored.replace(" ", "T") + "Z",
                    is_replay=True,
                )
            )["disposition"]
            == "ACCEPTED"
        )
        if db_engine.dialect.name == "sqlite":
            with db_engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE sensor_events SET measured_at=:stored WHERE event_id=:key"
                    ),
                    {"stored": stored, "key": key},
                )
    before = dashboard_state(db_engine)
    headers = bearer(login(auth_client)["access_token"])

    def page(params):
        response = auth_client.get(
            "/api/v1/sensor-logs", params=params, headers=headers
        )
        assert response.status_code == 200, response.text
        return response.json()

    current = page(
        {
            "from": "2026-11-10T00:00:00Z",
            "to": "2026-11-10T00:00:01Z",
            "page_size": page_size,
        }
    )
    assert current["items"][0]["event_id"] == "A"
    ids = [row["event_id"] for row in current["items"]]
    assert (
        dashboard.ingest(
            event(
                fake_clock, "late", measured_at="2026-11-10T00:00:00Z", is_replay=True
            )
        )["disposition"]
        == "ACCEPTED"
    )
    after_ingest = dashboard_state(db_engine)
    while current["next_continuation"]:
        params = {"continuation": current["next_continuation"]}
        current = page(params)
        assert page(params) == current
        ids.extend(row["event_id"] for row in current["items"])
        assert len(ids) <= 6
    assert ids == ["A", "B", "C", "D", "E", "F"]
    assert dashboard_state(db_engine) == after_ingest
    assert before["sensor_events"] == [
        row for row in after_ingest["sensor_events"] if row.event_id != "late"
    ]
    if db_engine.dialect.name == "sqlite":
        with db_engine.connect() as connection:
            stored = dict(
                connection.execute(
                    text("SELECT event_id, measured_at FROM sensor_events")
                ).all()
            )
        assert {key: stored[key] for key in encodings} == encodings


def test_history_raw_cursor_auth_binding(auth_client, dashboard, fake_clock):
    for uid in ("a", "b"):
        dashboard.ingest(
            event(
                fake_clock,
                uid,
                measured_at=(fake_clock.utcnow() - timedelta(seconds=1)).isoformat(),
                measurements={},
            )
        )
    headers = bearer(login(auth_client)["access_token"])
    response = auth_client.get("/api/v1/sensor-logs?page_size=1", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert (
        len(body["items"]) == 1 and body["items"][0]["quality_summary"] == "ALL_INVALID"
    )
    assert all(q["value"] is None for q in body["items"][0]["quantities"].values())
    token = body["next_continuation"]
    assert (
        auth_client.get(
            "/api/v1/sensor-logs", params={"continuation": token}, headers=headers
        ).status_code
        == 200
    )
    assert (
        auth_client.get(
            "/api/v1/sensor-logs",
            params={"continuation": token, "page_size": 1},
            headers=headers,
        ).status_code
        == 422
    )
    home = bearer(login(auth_client, "Nhà")["access_token"])
    assert (
        auth_client.get(
            "/api/v1/sensor-logs", params={"continuation": token}, headers=home
        ).status_code
        == 422
    )
    fake_clock.advance(wall_seconds=3601)
    assert (
        auth_client.get(
            "/api/v1/sensor-logs", params={"continuation": token}, headers=headers
        ).status_code
        == 401
    )
    fresh = bearer(login(auth_client)["access_token"])
    assert (
        auth_client.get(
            "/api/v1/sensor-logs", params={"continuation": token}, headers=fresh
        ).status_code
        == 200
    )


def test_history_readiness_before_empty_filter(auth_client, dashboard, db_engine):
    from sqlalchemy import update

    from michan_backend.dashboard.models import DashboardCatalog

    with db_engine.begin() as c:
        c.execute(update(DashboardCatalog.__table__).values(fingerprint="a" * 64))
    response = auth_client.get(
        "/api/v1/sensor-logs?sensor_id=absent",
        headers=bearer(login(auth_client)["access_token"]),
    )
    assert (
        response.status_code == 503
        and response.json()["code"] == "DATA_INTEGRITY_ERROR"
    )


def test_http_raw_pages_and_retry(auth_client, dashboard, fake_clock):
    import json
    from decimal import Decimal

    from tests.contract.test_auth_api import validate_response

    path = "/api/v1/sensor-logs"
    headers = bearer(login(auth_client)["access_token"])
    measured = (fake_clock.utcnow() - timedelta(seconds=1)).isoformat()
    precise = Decimal("25.12345678901234567890123456789")

    def packet(key, **changes):
        return event(fake_clock, key, measured_at=measured, **changes)

    first = packet("a", measurements={"temperature": precise})
    for item in (first, packet("c", measurements={})):
        assert dashboard.ingest(item)["disposition"] == "ACCEPTED"
    assert dashboard.ingest(dict(first, is_replay=True))["disposition"] == "DUPLICATE"
    assert (
        dashboard.ingest(
            dict(first, measurements={"temperature": precise, "humidity": 50})
        )["disposition"]
        == "EVENT_ID_CONFLICT"
    )

    def page(params):
        response = auth_client.get(path, params=params, headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        validate_response(response, "SensorLogsResponse")
        return json.loads(response.content, parse_float=Decimal)

    start = page({"page_size": 1, "sensor_id": "dht-01", "gateway_id": "test-gateway"})
    (row,) = start["items"]
    assert row["event_id"] == "a" and row["quality_summary"] == "PARTIAL"
    assert row["quantities"]["temperature"]["value"] == precise
    assert row["quantities"]["humidity"]["value"] is None
    assert not row["is_replay"]
    assert dashboard.ingest(packet("b", is_replay=True))["disposition"] == "ACCEPTED"
    cursor = start["next_continuation"]
    end = page({"continuation": cursor})
    assert page({"continuation": cursor}) == end
    assert end["query"] == start["query"] and end["next_continuation"] is None
    assert [r["event_id"] for r in end["items"]] == ["c"]
    assert end["items"][0]["quality_summary"] == "ALL_INVALID"
    assert [r["event_id"] for r in page({})["items"]] == ["a", "b", "c"]
    assert page({"sensor_id": "absent"})["items"] == []
    assert (
        auth_client.get(
            path, params={"continuation": "x" + cursor}, headers=headers
        ).status_code
        == 422
    )


@pytest.mark.parametrize("path", ["/api/v1/sensors/latest", "/api/v1/sensor-logs"])
def test_sensor_read_admission_and_validation(
    auth_client, auth_app, dashboard, accounts, path
):
    origin = {"Origin": "http://localhost:5173"}
    response = auth_client.get(path, params={"unknown": "private"}, headers=origin)
    assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["access-control-allow-origin"] == origin["Origin"]

    headers = {**origin, **bearer(login(auth_client)["access_token"])}
    budget = ("reads", accounts["admin"])
    before = len(auth_app.state.abuse_control.snapshot().get(budget, ()))
    for params, body in [
        ([("gateway_id", "a"), ("gateway_id", "b")], b""),
        ({"sensor_id": ""}, b""),
        ({"unknown": "private"}, b""),
        ({}, b"{}"),
    ]:
        response = auth_client.request(
            "GET", path, params=params, content=body, headers=headers
        )
        assert (
            response.status_code == 422
            and response.json()["code"] == "VALIDATION_ERROR"
        )
        assert response.json()["errors"] and "private" not in response.text
        assert response.headers["access-control-allow-origin"] == origin["Origin"]
    assert len(auth_app.state.abuse_control.snapshot()[budget]) == before + 4


def test_history_http_time_window(auth_client, dashboard, fake_clock):
    from michan_backend.dashboard.responses import stamp

    path = "/api/v1/sensor-logs"
    headers = bearer(login(auth_client)["access_token"])
    upper = fake_clock.utcnow()
    lower = upper - timedelta(days=7)
    for key, measured_at in [("lower", lower), ("upper", upper)]:
        assert (
            dashboard.ingest(
                event(
                    fake_clock,
                    key,
                    measured_at=stamp(measured_at),
                    is_replay=True,
                )
            )["disposition"]
            == "ACCEPTED"
        )
    bounds = {"from": stamp(lower), "to": stamp(upper)}
    page = auth_client.get(path, params={**bounds, "page_size": 1000}, headers=headers)
    assert page.status_code == 200
    (row,) = page.json()["items"]
    assert row["event_id"] == "lower" and row["measured_at"] == stamp(lower)
    assert row["received_at"] == stamp(upper) and row["is_replay"]
    assert page.json()["next_continuation"] is None
    default = auth_client.get(path, headers=headers)
    assert default.status_code == 200 and default.json()["items"] == []
    assert default.json()["query"] == {
        "from": stamp(upper - timedelta(days=1)),
        "to": stamp(upper),
        "sensor_id": None,
        "gateway_id": None,
        "page_size": 100,
        "order": "asc",
    }
    for invalid in [
        {"from": stamp(lower)},
        {**bounds, "to": stamp(upper + timedelta(microseconds=1))},
        {**bounds, "from": stamp(upper)},
        {"page_size": "1.0"},
        {"page_size": "1001"},
    ]:
        error = auth_client.get(path, params=invalid, headers=headers)
        assert error.status_code == 422 and error.json()["errors"]
