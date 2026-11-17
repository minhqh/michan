import secrets

import pytest

from tests.contract.test_gateway_handshake import denial
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_rotation_and_revocation_take_effect_only_at_restart(gateway_host):
    host = gateway_host
    old_key, new_key = host.credential, secrets.token_urlsafe(32)
    before = host.http.get("/api/v1/system-settings", headers=host.login()).json()
    host.env["GATEWAY_CREDENTIAL"] = new_key
    with host.connect() as socket:
        frames(socket)
    denial(host, 401, "GATEWAY_AUTH_FAILED", additional_headers={"Authorization": "Bearer " + new_key})
    host.stop()
    host.start()
    denial(host, 401, "GATEWAY_AUTH_FAILED")
    host.credential = new_key
    with host.connect() as socket:
        frames(socket)
    host.stop()
    host.env.pop("GATEWAY_CREDENTIAL")
    host.start()
    denial(host, 401, "GATEWAY_AUTH_FAILED")
    after = host.http.get("/api/v1/system-settings", headers=host.login()).json()
    assert before["settings_version"] == after["settings_version"]
    assert before["updated_at"] == after["updated_at"]
    logs = host.log_path.read_text(encoding="utf-8")
    assert old_key not in logs and new_key not in logs
