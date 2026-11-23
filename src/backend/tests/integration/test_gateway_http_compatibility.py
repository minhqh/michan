import json

import pytest

from tests.contract.test_gateway_handshake import denial
from tests.http_contract_support import DOCUMENT, OPERATIONS
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_ws_and_human_budgets_and_credentials_are_independent(gateway_host):
    host = gateway_host
    headers = host.login()
    for _ in range(120):
        assert host.http.get("/api/v1/gateways", headers=headers).status_code == 200
    limited = host.http.get("/api/v1/gateways", headers=headers)
    assert limited.status_code == 429 and "Retry-After" in limited.headers
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                                "gateway_id": "test-gateway", "config_version": 1}))
    assert host.http.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + host.credential}).status_code == 401
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers=headers)


def test_websocket_route_does_not_change_http_inventory(auth_app):
    paths = auth_app.api.openapi()["paths"]
    assert paths.keys() == DOCUMENT["paths"].keys()
    assert {(method, path): op["operationId"] for path, methods in paths.items()
            for method, op in methods.items()} == OPERATIONS
    assert "/api/v1/events" not in paths
    assert "/ws/v1/gateway" not in paths
