"""Real SQLite/PostgreSQL chart selection, precision and snapshot tests."""

import json
from datetime import timedelta
from decimal import Decimal
from threading import Thread
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import event as sql_event
from sqlalchemy import text, update

from michan_backend.common.abuse_control import LIMITS
from michan_backend.dashboard.chart_schemas import ChartResponse
from michan_backend.dashboard.models import DashboardCatalog
from michan_backend.dashboard.responses import stamp
from tests.auth_support import bearer, login
from tests.dashboard_support import event

PATH = "/api/v1/sensor-history/chart"


def bounds(clock, count=13, sensor="dht-01"):
    end = clock.utcnow()
    return {"from": stamp(end - timedelta(seconds=count * 10)), "to": stamp(end),
            "sensor_id": sensor, "point_count": str(count)}


def get_chart(client, headers, params):
    response = client.get(PATH, params=params, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = json.loads(response.content, parse_float=Decimal, parse_int=Decimal)
    # JSON integers stay integers for the strict DTO; exact measurement values are Decimals.
    for series in result["series"]:
        for point in series["points"]:
            point["sample_count"] = int(point["sample_count"])
    result["query"]["point_count"] = int(result["query"]["point_count"])
    ChartResponse.model_validate(result)
    return result


def put(dashboard, clock, key, when, measurements, sensor="dht-01"):
    result = dashboard.ingest(event(clock, key, measured_at=stamp(when),
                                    measurements=measurements, sensor_id=sensor, is_replay=True))
    assert result["disposition"] == "ACCEPTED", result


@pytest.mark.parametrize("count", [11, 13, 15])
@pytest.mark.parametrize("sensor", ["dht-01", "ldr-01"])
def test_empty_exact_count_and_centers(auth_client, dashboard, fake_clock, count, sensor):
    params = bounds(fake_clock, count, sensor)
    result = get_chart(auth_client, bearer(login(auth_client)["access_token"]), params)
    assert result["query"] == {**params, "point_count": count}
    assert [s["quantity"] for s in result["series"]] == (
        ["temperature", "humidity"] if sensor == "dht-01" else ["light"])
    start = fake_clock.utcnow() - timedelta(seconds=count * 10)
    for series in result["series"]:
        assert len(series["points"]) == count
        for index, point in enumerate(series["points"]):
            assert point == {"bucket_at": stamp(start + timedelta(seconds=index * 10 + 5)),
                             "measured_at": None, "value": None, "quality": "NO_DATA", "sample_count": 0}


@pytest.mark.parametrize("count", [11, 13, 15])
def test_partial_valid_boundaries_ties_and_exact_values(auth_client, dashboard, fake_clock, count):
    headers = bearer(login(auth_client)["access_token"])
    params = bounds(fake_clock, count)
    start = fake_clock.utcnow() - timedelta(seconds=count * 10)
    precise = Decimal("25.12345678901234567890123456789")
    samples = [
        ("before", -1, {"temperature": 1, "humidity": 1}),
        ("lower", 0, {"temperature": 2, "humidity": 2}),
        ("z-tie", 4, {"temperature": 3, "humidity": -999}),
        ("a-tie", 4, {"temperature": precise, "humidity": None}),
        ("later-tie", 6, {"temperature": 4, "humidity": 60}),
        ("invalid-center", 5, {"temperature": -999}),
        ("next-bucket", 10, {"temperature": 10, "humidity": 70}),
        ("all-invalid", 25, {"temperature": None, "humidity": -999}),
        ("upper", count * 10, {"temperature": 50, "humidity": 100}),
    ]
    for key, seconds, measurements in samples:
        put(dashboard, fake_clock, key, start + timedelta(seconds=seconds), measurements)
    result = get_chart(auth_client, headers, params)
    temperature, humidity = [series["points"] for series in result["series"]]
    assert temperature[0]["value"] == precise and temperature[0]["sample_count"] == 4
    assert temperature[0]["measured_at"] == stamp(start + timedelta(seconds=4))
    assert humidity[0]["value"] == 60 and humidity[0]["sample_count"] == 2
    assert humidity[0]["measured_at"] == stamp(start + timedelta(seconds=6))
    assert temperature[1]["sample_count"] == 1 and temperature[1]["value"] == 10
    assert all(point["quality"] == "NO_DATA" for point in temperature[2:])
    assert all(point["quality"] == "NO_DATA" for point in humidity[2:])


def test_rational_microsecond_buckets_and_legacy_encodings(auth_client, dashboard, fake_clock, db_engine):
    end = fake_clock.utcnow()
    start = end - timedelta(microseconds=13)
    for index in range(13):
        put(dashboard, fake_clock, f"micro-{index}", start + timedelta(microseconds=index), {"light": index}, "ldr-01")
    params = {"from": stamp(start), "to": stamp(end), "sensor_id": "ldr-01", "point_count": "11"}
    result = get_chart(auth_client, bearer(login(auth_client)["access_token"]), params)
    points = result["series"][0]["points"]
    assert sum(point["sample_count"] for point in points) == 13
    assert [point["value"] for point in points] == [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12]
    assert all(point["quality"] == "VALID" for point in points)
    if db_engine.dialect.name == "sqlite":
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE sensor_events SET measured_at=replace(measured_at,' ','T')"))
        assert get_chart(auth_client, bearer(login(auth_client)["access_token"]), params) == result


def test_default_count_offset_normalization_and_full_seven_days(auth_client, dashboard, fake_clock):
    params = {"from": "2026-11-03T07:00:00+07:00", "to": "2026-11-10T07:00:00+07:00", "sensor_id": "ldr-01"}
    result = get_chart(auth_client, bearer(login(auth_client)["access_token"]), params)
    assert result["query"] == {"from": "2026-11-03T00:00:00Z", "to": "2026-11-10T00:00:00Z",
                              "sensor_id": "ldr-01", "point_count": 13}


@pytest.mark.parametrize("patch,field", [
    ({"from": None}, "from"), ({"to": None}, "to"), ({"sensor_id": None}, "sensor_id"),
    ({"from": "2026-11-10T00:00:00"}, "from"),
    ({"to": "2026-11-10T00:00:00+01:60"}, "to"),
    ({"from": "2026-01-01T00:00:00Z"}, "from"),
    ({"from": "9999-12-31T23:59:59Z"}, "from"),
    ({"sensor_id": "absent"}, "sensor_id"), ({"sensor_id": "reed-01"}, "sensor_id"),
    ({"sensor_id": ""}, "sensor_id"),
    *[({"point_count": value}, "point_count") for value in ["", "12", "11.0", "+11", " 11", "1e1", "١١", "0", "9" * 10000]],
])
def test_validation(auth_client, dashboard, fake_clock, patch, field):
    params = bounds(fake_clock)
    params.update(patch)
    params = {key: value for key, value in params.items() if value is not None}
    response = auth_client.get(PATH, params=params, headers=bearer(login(auth_client)["access_token"]))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert field in [error["field"] for error in response.json()["errors"]]


def test_post_admission_duplicates_extras_body_and_rate(auth_client, auth_app, accounts, dashboard, fake_clock):
    params = bounds(fake_clock)
    assert auth_client.get(PATH, params={"unknown": "secret"}).status_code == 401
    headers = {**bearer(login(auth_client)["access_token"]), "Origin": "http://localhost:5173"}
    for pairs, body in [([*params.items(), ("sensor_id", "ldr-01")], b""),
                        ([*params.items(), ("unknown", "secret")], b""), (params, b"{}")]:
        response = auth_client.request("GET", PATH, params=pairs, content=body, headers=headers)
        assert response.status_code == 422 and "secret" not in response.text
        assert response.headers["cache-control"] == "no-store"
    control = auth_app.state.abuse_control
    assert len(control.snapshot()["reads", accounts["admin"]]) == 3
    for _ in range(LIMITS["reads"] - 3):
        control.admit("chart-test", "listSensorLogs", user_id=accounts["admin"])
    response = auth_client.get(PATH, params=params, headers=headers)
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    assert response.headers["cache-control"] == "no-store"
    assert "retry-after" in response.headers["access-control-expose-headers"].lower()


@pytest.mark.parametrize("username", ["Minh", "Nhà"])
def test_auth_roles_reauthorization_and_expiry(auth_client, auth_app, dashboard, fake_clock, monkeypatch, username):
    headers = bearer(login(auth_client, username)["access_token"])
    params = bounds(fake_clock)
    assert auth_client.get(PATH, params=params, headers=headers).status_code == 200
    identity = auth_app.state.identity
    original = identity.authenticate
    with monkeypatch.context() as context:
        context.setattr(identity, "authenticate", lambda _: SimpleNamespace(user_id="test", role="other"))
        assert auth_client.get(PATH, params=params, headers=headers).status_code == 403
    def revoke(value):
        principal = original(value)
        identity.logout(value)
        return principal
    with monkeypatch.context() as context:
        context.setattr(identity, "authenticate", revoke)
        assert auth_client.get(PATH, params=params, headers=headers).status_code == 401
    fresh = bearer(login(auth_client, username)["access_token"])
    fake_clock.advance(wall_seconds=3601)
    assert auth_client.get(PATH, params=params, headers=fresh).status_code == 401


def test_readiness_and_dto_invariants(auth_client, dashboard, fake_clock, db_engine):
    from copy import deepcopy

    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import ValidationError as SchemaValidationError

    headers = bearer(login(auth_client)["access_token"])
    result = get_chart(auth_client, headers, bounds(fake_clock))
    validator = Draft202012Validator(ChartResponse.model_json_schema())
    validator.validate(result)
    malformed = deepcopy(result)
    malformed["series"][0]["points"].pop()
    with pytest.raises(SchemaValidationError):
        validator.validate(malformed)
    malformed = deepcopy(result)
    malformed["series"][0]["unit"] = "%"
    with pytest.raises(SchemaValidationError):
        validator.validate(malformed)
    result["series"][0]["points"][0]["sample_count"] = 1
    with pytest.raises(ValidationError):
        ChartResponse.model_validate(result)
    with pytest.raises(SchemaValidationError):
        validator.validate(result)
    with db_engine.begin() as connection:
        connection.execute(update(DashboardCatalog).values(fingerprint="a" * 64))
    response = auth_client.get(PATH, params=bounds(fake_clock, sensor="absent"), headers=headers)
    assert response.status_code == 503 and response.json()["code"] == "DATA_INTEGRITY_ERROR"


def test_postgres_concurrent_insert_same_statement_snapshot(auth_client, dashboard, fake_clock, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL READ COMMITTED concurrency assertion")
    headers = bearer(login(auth_client)["access_token"])
    params = bounds(fake_clock)
    start = fake_clock.utcnow() - timedelta(seconds=130)
    put(dashboard, fake_clock, "existing", start + timedelta(seconds=3), {"temperature": 25})
    statements, failures = [], []
    def after_execute(connection, cursor, statement, parameters, context, executemany):
        if "/* sensor_history_chart */" not in statement:
            return
        statements.append(statement)
        if len(statements) != 1:
            return
        def insert():
            try:
                put(dashboard, fake_clock, "concurrent", start + timedelta(seconds=5), {"temperature": 30})
            except Exception as error:  # noqa: BLE001 - propagate worker failures to the assertion thread.
                failures.append(error)
        thread = Thread(target=insert)
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive() and not failures
    sql_event.listen(db_engine, "after_cursor_execute", after_execute)
    try:
        first = get_chart(auth_client, headers, params)["series"][0]["points"][0]
        assert len(statements) == 1
        second = get_chart(auth_client, headers, params)["series"][0]["points"][0]
        assert len(statements) == 2
    finally:
        sql_event.remove(db_engine, "after_cursor_execute", after_execute)
    assert first["value"] == 25 and first["sample_count"] == 1
    assert second["value"] == 30 and second["sample_count"] == 2


def test_postgres_timezone_independent_interval(dashboard, fake_clock, db_engine, db_sessions):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL timezone behavior")
    from michan_backend.dashboard.chart_repository import read_chart_rows
    from michan_backend.dashboard.chart_schemas import chart_query
    from michan_backend.dashboard.repository import readiness

    params = bounds(fake_clock)
    start = fake_clock.utcnow() - timedelta(seconds=130)
    put(dashboard, fake_clock, "offset-sample", start + timedelta(seconds=5), {"temperature": 25})
    with db_sessions() as session:
        _, catalog, _ = readiness(session, "test-gateway")
        sensor = next(sensor for sensor in catalog["sensors"] if sensor["sensor_id"] == "dht-01")
        session.execute(text("SET LOCAL TIME ZONE 'Pacific/Honolulu'"))
        rows = read_chart_rows(session, chart_query(params.items()), sensor)
        assert len(rows) == 1
        assert rows[0]["bucket_index"] == 0 and rows[0]["sample_count"] == 1
        assert rows[0]["measured_at"] == start + timedelta(seconds=5)
