import json
import time

import pytest

from tests.contract.test_gateway_handshake import validate
from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_settings_transport import patch

pytestmark = pytest.mark.gateway_transport


@pytest.mark.parametrize("changes,code", [({"config_version": True}, "SETTINGS_INVALID"),
    ({"config_version": 999}, "SETTINGS_INVALID"), ({"extra": 1}, "SETTINGS_INVALID"),
    ({"config_version": 1}, "SETTINGS_STALE")])
def test_receipt_closed_schema_stale_future_and_no_false_sync(gateway_host, changes, code):
    host = gateway_host
    headers = host.login()
    patch(host, headers, 33)
    with host.connect() as socket:
        _, snapshot = frames(socket)
        validate(snapshot, "settingsSnapshot")
        assert set(snapshot["settings"]) == {"automation_mode", "temperature_threshold"}
        receipt = {"type": "settings.applied", "schema_version": 1, "gateway_id": "test-gateway",
                   "config_version": snapshot["config_version"]}
        socket.send(json.dumps(receipt | changes))
        error = json.loads(socket.recv(timeout=5))
        validate(error, "protocolError")
        assert error["code"] == code
        assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"] == "PENDING"
        socket.send(json.dumps(receipt))
        for _ in range(50):
            sync = host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]
            if sync["status"] == "SYNCED":
                break
            time.sleep(0.05)
        assert sync["status"] == "SYNCED"
