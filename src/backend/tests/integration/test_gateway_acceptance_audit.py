"""Post-implementation behavioral coverage added during the authorized audit."""
import json
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from michan_backend.dashboard.models import SensorEvent
from michan_backend.system_settings.models import GatewaySyncState
from tests.auth_support import business_snapshot
from tests.contract.test_gateway_handshake import denial, validate
from tests.contract.test_gateway_telemetry import event, result
from tests.dashboard_support import dashboard_state
from tests.gateway_transport_support import wait_ready_observation_persisted
from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_backpressure import entered

pytestmark = pytest.mark.gateway_transport


def receive(socket, kind):
    while True:
        frame = json.loads(socket.recv(timeout=5))
        if frame["type"] == kind:
            return frame
        assert frame["type"] == "settings.snapshot"
        validate(frame, "settingsSnapshot")


def test_failed_auth_has_zero_durable_mutation_and_preserves_current(gateway_host, db_engine):
    host = gateway_host
    human = host.login()
    with host.connect() as current:
        frames(current)
        # Drain the initial trusted ready observation before taking a DB snapshot.
        wait_ready_observation_persisted(host, db_engine)
        initial = host.command("snapshot")["connection"]
        before = business_snapshot(db_engine)
        for headers in ({}, human, {"Authorization": "Bearer wrong"},
                        {"Authorization": "Basic invalid"},
                        [("Authorization", "Bearer " + host.credential)] * 2):
            denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers=headers)
            assert business_snapshot(db_engine) == before
            assert host.command("snapshot")["connection"] == initial
        with db_engine.connect() as connection:
            assert connection.execute(select(SensorEvent)).all() == []
        current.send(json.dumps(event("still-authorized")))
        assert result(current)["disposition"] == "ACCEPTED"


@pytest.mark.parametrize("change", [{"heartbeat_id": "0" * 32}, {"extra": True},
                                   {"heartbeat_id": None}])
def test_invalid_heartbeat_does_not_observe_or_consume_challenge(gateway_host, change):
    host = gateway_host
    with host.connect() as socket:
        ready, settings = frames(socket)
        validate(ready, "connectionReady")
        validate(settings, "settingsSnapshot")
        host.command("advance", monotonic=20, wall=20)
        request = receive(socket, "heartbeat.request")
        validate(request, "heartbeatRequest")
        before = host.command("snapshot")["connection"]
        reply = dict(request, type="heartbeat.response")
        socket.send(json.dumps(reply | change))
        error = receive(socket, "protocol.error")
        validate(error, "protocolError")
        assert error["code"] == "HEARTBEAT_INVALID"
        assert host.command("snapshot")["connection"] == before
        socket.send(json.dumps(reply))
        # A subsequent telemetry result fences reader processing of the reply.
        socket.send(json.dumps(event("barrier")))
        assert result(socket)["disposition"] == "ACCEPTED"
        host.command("advance", monotonic=40)
        assert host.command("snapshot")["connection"][0] == "ONLINE"


def test_rate_rejection_reserves_no_event_key_or_diagnostic(gateway_host, db_engine):
    host = gateway_host
    now = datetime.now(UTC).isoformat()
    host.command("freeze", utc=now)
    with host.connect() as socket:
        frames(socket)
        payload = event("one-key", measured_at=now)
        for index in range(10):
            socket.send(json.dumps(payload))
            assert result(socket)["disposition"] == ("ACCEPTED" if index == 0 else "DUPLICATE")
        before = dashboard_state(db_engine)
        socket.send(json.dumps(event("rejected-key", measured_at=now)))
        rejected = result(socket)
        assert rejected["disposition"] == "RATE_LIMITED"
        assert rejected["retry_after_seconds"] == 10
        after = dashboard_state(db_engine)
        # last_seen is independently persisted; compare every telemetry table.
        for name in before:
            if name != "gateway_last_seen":
                assert after[name] == before[name]
        host.command("advance", monotonic=1)
        socket.send(json.dumps(event("rejected-key", measured_at=now)))
        assert result(socket)["disposition"] == "ACCEPTED"


def test_result_after_commit_and_received_at_before_queue_delay(gateway_host, db_engine):
    host = gateway_host
    admitted_at = datetime.now(UTC).isoformat()
    host.command("freeze", utc=admitted_at)
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="transaction", mode="block")
        payload = event("admission-time", measured_at=admitted_at)
        socket.send(json.dumps(payload))
        try:
            entered(host, "transaction")
            with db_engine.connect() as connection:
                assert connection.execute(select(SensorEvent)).all() == []
            with pytest.raises(TimeoutError):
                socket.recv(timeout=0.1)
            host.command("advance", wall=31)
        finally:
            host.command("fault", target="transaction", mode="clear")
        accepted = result(socket)
        assert accepted["disposition"] == "ACCEPTED"
        assert datetime.fromisoformat(accepted["event"]["received_at"]) == datetime.fromisoformat(admitted_at)
        with db_engine.connect() as connection:
            assert connection.execute(select(SensorEvent.event_id)).scalars().all() == ["admission-time"]


def test_duplicate_receipts_preserve_ack_timestamp_and_restart_clears_only_at_ready(gateway_host, db_engine):
    host = gateway_host
    with host.connect() as socket:
        _, settings = frames(socket)
        receipt = {"type": "settings.applied", "schema_version": 1, "gateway_id": "test-gateway",
                   "config_version": settings["config_version"]}
        def row():
            with db_engine.connect() as connection:
                return connection.execute(select(GatewaySyncState.__table__)).one()
        socket.send(json.dumps(receipt))
        deadline = time.monotonic() + 5
        while row().acknowledged_gateway_version is None:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        first = row()
        host.command("advance", wall=10)
        socket.send(json.dumps(receipt))
        socket.send(json.dumps(receipt))
        # The one data worker processes earlier receipts before this event.
        socket.send(json.dumps(event("receipt-barrier")))
        assert result(socket)["disposition"] == "ACCEPTED"
        assert row() == first
    host.stop()
    host.start()
    assert row() == first
    with host.connect() as socket:
        frames(socket)
        cleared = row()
        assert cleared.acknowledged_gateway_version is None and cleared.last_ack_at is None


def test_backend_only_noop_and_rejected_patch_do_not_send_projection(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        _, settings = frames(socket)
        socket.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                                "gateway_id": "test-gateway", "config_version": settings["config_version"]}))
        deadline = time.monotonic() + 5
        while True:
            current = host.http.get("/api/v1/system-settings", headers=headers).json()
            if current["gateway_sync"]["status"] == "SYNCED":
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        original_sync = current["gateway_sync"]
        for field, value in (("away_mode", True), ("confirm_override_enabled", False),
                             ("max_sensor_age_seconds", 45), ("suggestion_ttl_seconds", 90)):
            response = host.http.patch("/api/v1/system-settings", headers=headers,
                                      json={"expected_version": current["settings_version"], field: value})
            assert response.status_code == 200
            current = response.json()
            assert current["gateway_sync"] == original_sync
        noop = host.http.patch("/api/v1/system-settings", headers=headers,
                              json={"expected_version": current["settings_version"], "away_mode": True})
        assert noop.status_code == 200 and noop.json() == current
        rejected = host.http.patch("/api/v1/system-settings", headers=headers,
                                  json={"expected_version": current["settings_version"], "temperature_threshold": 51})
        assert rejected.status_code == 422
        # Cross a poll boundary, then fence processing with a telemetry result.
        host.command("advance", monotonic=5)
        socket.send(json.dumps(event("no-notify")))
        frame = json.loads(socket.recv(timeout=5))
        assert frame["type"] == "telemetry.result" and frame["disposition"] == "ACCEPTED"
        with pytest.raises(TimeoutError):
            socket.recv(timeout=0.3)
        assert sum(entry["type"] == "settings.snapshot" for entry in host.command("metrics")["send"]["starts"]) == 1


def test_telemetry_and_transport_pong_do_not_renew_liveness(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        host.command("advance", monotonic=59, wall=59)
        socket.ping().wait(timeout=2)
        socket.send(json.dumps(event("still-sending")))
        # Do not use result(): that helper automatically answers heartbeats.
        while True:
            frame = json.loads(socket.recv(timeout=5))
            if frame["type"] == "telemetry.result":
                assert frame["disposition"] == "ACCEPTED"
                break
        assert host.http.get("/api/v1/gateways", headers=headers).json()["items"][0]["connection"]["status"] == "ONLINE"
        host.command("advance", monotonic=1)
        assert host.command("snapshot")["connection"][0] == "OFFLINE"
