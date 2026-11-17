import json

import pytest
from sqlalchemy import func, select
from websockets.exceptions import ConnectionClosed

from michan_backend.dashboard.models import SensorEvent
from tests.contract.test_gateway_handshake import denial
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_spoofed_forwarded_header_does_not_bypass_peer_budget(gateway_host):
    host = gateway_host
    for index in range(20):
        denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={"X-Forwarded-For": f"192.0.2.{index}"})
    denial(host, 429, "HANDSHAKE_LIMITED", additional_headers={"X-Forwarded-For": "192.0.2.250"})
    assert host.credential not in host.log_path.read_text(encoding="utf-8")


def test_secret_input_is_not_reflected_in_wire_or_runtime_log(gateway_host, db_engine):
    host = gateway_host
    sentinel = "PRIVATE-INPUT-MUST-NOT-APPEAR"
    human = host.login()["Authorization"]
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={"Authorization": human})
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={"Authorization": "Bearer " + sentinel})
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps({"type": sentinel, "schema_version": 1, "gateway_id": "test-gateway"}))
        response = socket.recv(timeout=5)
        assert sentinel not in response and host.credential not in response
        assert json.loads(response)["type"] == "protocol.error"
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
        assert sentinel not in closed.value.rcvd.reason
    log = host.log_path.read_text(encoding="utf-8")
    for secret in (sentinel, human, host.credential, host.env["DATABASE_URL"]):
        assert secret not in log
    with db_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(SensorEvent)) == 0


def test_control_flood_is_bounded_without_telemetry_mutation(gateway_host, db_engine):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        host.command("freeze", utc="2026-11-14T08:00:00+00:00")
        frame = json.dumps({"type": "heartbeat.response", "schema_version": 1,
                            "gateway_id": "test-gateway", "heartbeat_id": "0" * 32})
        for _ in range(21):
            socket.send(frame)
        with pytest.raises(ConnectionClosed) as closed:
            while True:
                socket.recv(timeout=5)
        assert closed.value.rcvd.code == 1013
        metrics = host.command("metrics")
        assert metrics["high_water"] <= 64 and metrics["send"]["max_active"] == 1
    with db_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(SensorEvent)) == 0
