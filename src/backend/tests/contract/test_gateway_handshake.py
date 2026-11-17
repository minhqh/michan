import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from websockets.exceptions import InvalidStatus

pytestmark = pytest.mark.gateway_transport
DRAFT = Path(__file__).resolve().parents[4] / "src/backend/contracts/drafts/gateway/gateway-wire.schema.json"


def validate(value, definition):
    schema = json.loads(DRAFT.read_bytes())
    Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + definition},
                        format_checker=FormatChecker()).validate(value)
    if definition not in {"handshake", "handshakeDenial"}:
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)


def denial(host, status, code, **options):
    with pytest.raises(InvalidStatus) as error:
        host.connect(**options)
    response = error.value.response
    assert response.status_code == status
    body = json.loads(response.body)
    validate(body, "handshakeDenial")
    assert body["error"]["code"] == code
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Type"].startswith("application/json")
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    if status in {429, 503}:
        assert response.headers["Retry-After"] == "10"


def test_real_typed_denials_and_origin(gateway_host):
    host = gateway_host
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={})
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={"Authorization": "Bearer wrong"})
    denial(host, 426, "UNSUPPORTED_PROTOCOL", subprotocols=[])
    denial(host, 403, "ORIGIN_FORBIDDEN", origin="https://untrusted.invalid")
    original = host.ws_url
    host.ws_url += "?credential=not-a-real-secret"
    try:
        denial(host, 401, "GATEWAY_AUTH_FAILED")
    finally:
        host.ws_url = original
    for origin in (None, "http://localhost:5173"):
        with host.connect(origin=origin) as socket:
            assert socket.subprotocol == "michan.gateway.v1"
            validate(json.loads(socket.recv(timeout=10)), "connectionReady")


def test_handshake_budget_has_typed_retry_after(gateway_host):
    for _ in range(20):
        denial(gateway_host, 401, "GATEWAY_AUTH_FAILED", additional_headers={})
    denial(gateway_host, 429, "HANDSHAKE_LIMITED", additional_headers={})
