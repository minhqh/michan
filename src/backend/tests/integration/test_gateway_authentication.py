import json

import pytest
from sqlalchemy import func, select
from websockets.exceptions import ConnectionClosed

from michan_backend.dashboard.models import SensorEvent
from tests.contract.test_gateway_handshake import denial

pytestmark = pytest.mark.gateway_transport


def frames(socket):
    ready = json.loads(socket.recv(timeout=10))
    snapshot = json.loads(socket.recv(timeout=10))
    assert ready["type"] == "connection.ready"
    assert snapshot["type"] == "settings.snapshot"
    assert ready["gateway_id"] == snapshot["gateway_id"] == "test-gateway"
    return ready, snapshot


def test_auth_business_identity_and_human_token_are_separate(gateway_host, db_engine):
    host = gateway_host
    human = host.login()
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers=human)
    with host.connect() as socket:
        frames(socket)
        denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={})
        assert host.http.get("/api/v1/gateways", headers=human).json()["items"][0]["connection"]["status"] == "ONLINE"
        socket.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                                "gateway_id": "other", "config_version": 1}))
        error = json.loads(socket.recv(timeout=10))
        assert error["code"] == "GATEWAY_MISMATCH"
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=10)
        assert closed.value.rcvd.code == 1008
    with db_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(SensorEvent)) == 0
    assert host.http.get("/api/v1/system-settings", headers=human).json()["gateway_sync"]["status"] == "PENDING"


def test_missing_credential_restart_keeps_human_http(gateway_host):
    host = gateway_host
    host.stop()
    host.env["GATEWAY_CREDENTIAL"] = "malformed"
    host.start()
    denial(host, 401, "GATEWAY_AUTH_FAILED")
    assert host.http.get("/api/v1/gateways", headers=host.login()).status_code == 200


def test_auth_timeout_holds_candidate_and_does_not_replace(gateway_host):
    host = gateway_host
    with host.connect() as old:
        frames(old)
        host.command("fault", target="authenticate", mode="block")
        try:
            denial(host, 408, "AUTH_TIMEOUT")
            denial(host, 429, "HANDSHAKE_LIMITED")
            assert host.command("snapshot")["connection"][0] == "ONLINE"
        finally:
            host.command("fault", target="authenticate", mode="clear")


@pytest.mark.parametrize("code", ["STORAGE_UNAVAILABLE", "SETUP_REQUIRED", "CONFIGURATION_ERROR", "DATA_INTEGRITY_ERROR"])
def test_storage_and_setup_denials_keep_existing_session(gateway_host, code):
    host = gateway_host
    with host.connect() as old:
        frames(old)
        host.command("fault", target="authenticate", mode="error", code=code)
        try:
            denial(host, 503, code)
            assert host.command("snapshot")["connection"][0] == "ONLINE"
        finally:
            host.command("fault", target="authenticate", mode="clear")


def test_gateway_credential_has_no_human_session_ttl(gateway_host):
    host = gateway_host
    with host.connect() as old:
        frames(old)
    host.command("advance", monotonic=3601, wall=3601)
    with host.connect() as new:
        frames(new)
        assert host.command("snapshot")["connection"][0] == "ONLINE"


def test_handshake_does_not_provision_missing_catalog(accounts, database_settings, db_engine, tmp_path):
    from tests.auth_support import business_snapshot
    from tests.gateway_transport_support import GatewayHost
    host = GatewayHost(database_settings, db_engine, tmp_path)
    before = business_snapshot(db_engine)
    try:
        host.start()
        denial(host, 503, "SETUP_REQUIRED")
    finally:
        host.stop()
    assert business_snapshot(db_engine) == before
