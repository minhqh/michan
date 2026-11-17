import json
import time

import pytest
from websockets.exceptions import ConnectionClosed

from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_settings_transport import patch

pytestmark = pytest.mark.gateway_transport


def test_ready_commit_failure_preserves_receipt_and_does_not_revive_old(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as old:
        _, snapshot = frames(old)
        old.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                            "gateway_id": "test-gateway", "config_version": snapshot["config_version"]}))
        for _ in range(50):
            sync = host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]
            if sync["status"] == "SYNCED":
                break
            time.sleep(0.05)
        assert sync["status"] == "SYNCED"
        host.command("fault", target="sql", mode="error", code="gateway_sync_state")
        try:
            with host.connect() as candidate:
                error = json.loads(candidate.recv(timeout=10))
                assert error["code"] == "INTERNAL_ERROR"
                with pytest.raises(ConnectionClosed) as closed:
                    candidate.recv(timeout=10)
                assert closed.value.rcvd.code == 1011
            assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"] == sync
            assert host.command("snapshot")["connection"][0] == "OFFLINE"
        finally:
            host.command("fault", target="sql", mode="clear")
    with host.connect() as current:
        frames(current)
        assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"] == "PENDING"


def test_receipt_before_and_after_patch_uses_durable_desired(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        _, snapshot = frames(socket)
        patch(host, headers, 34)
        receipt = {"type": "settings.applied", "schema_version": 1, "gateway_id": "test-gateway",
                   "config_version": snapshot["config_version"]}
        socket.send(json.dumps(receipt))
        while True:
            frame = json.loads(socket.recv(timeout=10))
            if frame["type"] == "protocol.error":
                assert frame["code"] == "SETTINGS_STALE"
                break
        assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"] == "PENDING"
