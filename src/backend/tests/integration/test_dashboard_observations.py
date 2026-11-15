from datetime import timedelta

import pytest

from michan_backend.dashboard.connection_memory import InMemoryConnectionObservations
from michan_backend.dashboard.service import DashboardService
from tests.dashboard_support import service


def test_connection_epoch_monotonic(
    dashboard, fake_clock, db_sessions, database_settings
):
    assert dashboard.trusted_gateways()["items"][0]["connection"]["status"] == "UNKNOWN"
    now = fake_clock.utcnow()
    dashboard.record_connection("test-gateway", "ONLINE", now)
    dashboard.record_connection("test-gateway", "OFFLINE", now - timedelta(seconds=1))
    conn = dashboard.trusted_gateways()["items"][0]["connection"]
    assert conn["status"] == "ONLINE"
    fresh = service(db_sessions, fake_clock, database_settings)
    restarted = fresh.trusted_gateways()["items"][0]["connection"]
    assert restarted["status"] == "UNKNOWN" and restarted["observed_at"] is None
    assert restarted["last_seen"] == conn["last_seen"]


def test_ordered_confirmed_projection(dashboard, fake_clock):
    now = fake_clock.utcnow()
    value = {
        "device_id": "servo-01",
        "state": "OPEN",
        "observed_at": now,
        "last_command_id": "cmd-1",
        "manual_override_until": now + timedelta(seconds=10),
        "source_revision": 2,
        "source_kind": "DRAFT_MOCK",
    }
    assert dashboard.record_confirmed(value) == "RECORDED"
    assert dashboard.record_confirmed(value) == "NO_CHANGE"
    assert (
        dashboard.record_confirmed(dict(value, source_revision=1, state="CLOSED"))
        == "IGNORED"
    )
    assert dashboard.record_confirmed(dict(value, state="CLOSED")) == "SOURCE_CONFLICT"
    assert (
        dashboard.record_confirmed(
            dict(
                value,
                source_revision=3,
                manual_override_until=now + timedelta(seconds=20),
            )
        )
        == "RECORDED"
    )
    assert (
        next(v for v in dashboard.trusted_devices()["items"] if v["device_id"] == "servo-01")[
            "confirmed_state"
        ]
        == "OPEN"
    )
    with pytest.raises(ValueError):
        dashboard.record_confirmed(dict(value, state="ON", source_revision=4))


def test_unavailable_source_is_successful_unknown(dashboard, fake_clock):
    from michan_backend.dashboard.ports import ConnectionObservationUnavailable

    dashboard.record_connection("test-gateway", "ONLINE", fake_clock.utcnow())

    class Unavailable:
        def snapshot(self, gateway_id):
            raise ConnectionObservationUnavailable()

    dashboard.connections = Unavailable()
    row = dashboard.trusted_gateways()["items"][0]["connection"]
    assert (
        row["status"] == "UNKNOWN"
        and row["observed_at"] is None
        and row["last_seen"] is not None
    )


def test_injected_connection_port_is_used_even_when_falsey(
    dashboard, db_sessions, fake_clock, database_settings
):
    class EmptyAdapter(InMemoryConnectionObservations):
        def __bool__(self):
            return False

    adapter = EmptyAdapter()
    service = DashboardService(
        db_sessions, fake_clock, database_settings, connections=adapter
    )
    service.record_connection("test-gateway", "ONLINE", fake_clock.utcnow())
    assert adapter.snapshot("test-gateway") == ("ONLINE", fake_clock.utcnow())
    assert service.trusted_gateways()["items"][0]["connection"]["status"] == "ONLINE"

@pytest.mark.parametrize("freshness", ["NO_DATA", "FRESH", "STALE", "UNKNOWN"])
@pytest.mark.parametrize("error", [None, "MISSING", "INVALID"])
def test_connection_confirmation_and_sensor_matrix(dashboard, fake_clock, freshness, error):
    from datetime import timedelta

    from michan_backend.dashboard.responses import stamp
    from tests.dashboard_support import event

    now = fake_clock.utcnow()
    if freshness != "NO_DATA":
        assert dashboard.ingest(event(fake_clock, "valid"))["disposition"] == "ACCEPTED"
    fake_clock.advance(wall_seconds=1)
    if error:
        measurements = {} if error == "MISSING" else {"temperature": "invalid"}
        assert dashboard.ingest(event(fake_clock, "error", measurements=measurements))["disposition"] == "ACCEPTED"
    fake_clock.advance(wall_seconds={"STALE": 30, "UNKNOWN": -4}.get(freshness, 0))
    assert dashboard.record_confirmed({
        "device_id": "servo-01", "state": "OPEN", "observed_at": now,
        "source_revision": 1, "source_kind": "DRAFT_MOCK", "last_command_id": None,
        "manual_override_until": None,
    }) == "RECORDED"
    for index, status in enumerate(("UNKNOWN", "ONLINE", "OFFLINE")):
        observed = now + timedelta(seconds=index)
        if index:
            dashboard.record_connection("test-gateway", status, observed)
        conn = dashboard.trusted_gateways()["items"][0]["connection"]
        assert conn["status"] == status and conn["observed_at"] == (stamp(observed) if index else None)
        devices = {d["device_id"]: d for d in dashboard.trusted_devices()["items"]}
        assert devices["servo-01"]["confirmed_state"] == "OPEN"
        assert devices["servo-01"]["last_updated"] == stamp(now)
        assert devices["fan-01"]["confirmed_state"] == "UNKNOWN" and devices["fan-01"]["last_updated"] is None
        reading = dashboard.trusted_latest(sensor_id="dht-01")["items"][0]["quantities"]["temperature"]
        assert reading["freshness"] == freshness
        assert reading["quality"] == (error or ("UNKNOWN" if freshness == "NO_DATA" else "VALID"))
        if freshness == "NO_DATA":
            assert reading["value"] is None and reading["source"] is None
        else:
            assert reading["value"] == 25
            assert reading["source"] == {"event_id": "valid", "measured_at": stamp(now), "received_at": stamp(now)}
        if error:
            error_at = stamp(now + timedelta(seconds=1))
            assert reading["error"]["source"] == {"event_id": "error", "measured_at": error_at, "received_at": error_at}
        else:
            assert reading["error"] is None


def test_offline_fan_and_open_reed_do_not_confirm_servo(
    dashboard, auth_app, auth_client, gateway_adapter, fake_clock,
):
    from tests.auth_support import bearer, login
    from tests.dashboard_support import event

    service = auth_app.state.dashboard
    headers = bearer(login(auth_client)["access_token"])
    confirmed_at = fake_clock.utcnow()
    assert service.record_confirmed({
        "device_id": "fan-01", "state": "ON", "observed_at": confirmed_at,
        "source_revision": 1, "source_kind": "DRAFT_MOCK", "last_command_id": "confirmed-fan",
        "manual_override_until": None,
    }) == "RECORDED"
    context = gateway_adapter.connect("settings-epoch")
    assert gateway_adapter.receive(context) == "accepted"
    fake_clock.advance(wall_seconds=5)
    assert service.ingest(event(fake_clock, "reed-open", sensor_id="reed-01",
                                measurements={"door_open": 1}))["disposition"] == "ACCEPTED"
    service.record_connection("test-gateway", "OFFLINE", fake_clock.utcnow())

    def read(path):
        response = auth_client.get("/api/v1/" + path, headers=headers)
        assert response.status_code == 200
        return response.json()["items"]

    assert read("gateways")[0]["connection"]["status"] == "OFFLINE"
    devices = {item["device_id"]: item for item in read("devices")}
    assert devices["fan-01"]["confirmed_state"] == "ON"
    assert devices["fan-01"]["last_updated"] == confirmed_at.isoformat().replace("+00:00", "Z")
    assert devices["fan-01"]["last_command_id"] == "confirmed-fan"
    servo = devices["servo-01"]
    assert servo["confirmed_state"] == "UNKNOWN"
    assert all(servo[field] is None for field in ("last_updated", "last_command_id", "manual_override_until"))
    reed = read("sensors/latest?sensor_id=reed-01")[0]["quantities"]["door_open"]
    assert reed["value"] == 1 and reed["source"]["event_id"] == "reed-open"
