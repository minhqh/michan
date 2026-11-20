import time

import pytest

from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_connection_observation_persists_across_restart(gateway_host):
    host = gateway_host
    headers = host.login()
    assert host.http.get("/api/v1/gateways", headers=headers).json()["items"][0]["connection"]["status"] == "UNKNOWN"
    with host.connect() as socket:
        frames(socket)
        online = host.http.get("/api/v1/gateways", headers=headers).json()["items"][0]["connection"]
        assert online["status"] == "ONLINE" and online["last_seen"] is not None
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        offline = host.http.get("/api/v1/gateways", headers=headers).json()["items"][0]["connection"]
        if offline["status"] == "OFFLINE":
            break
        time.sleep(0.05)
    assert offline["status"] == "OFFLINE"
    time.sleep(0.5)
    host.stop()
    host.start()
    restart = host.http.get("/api/v1/gateways", headers=host.login()).json()["items"][0]["connection"]
    assert restart["status"] == "UNKNOWN" and restart["observed_at"] is None
    assert restart["last_seen"] >= online["last_seen"]
