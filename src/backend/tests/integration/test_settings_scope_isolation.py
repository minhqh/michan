from copy import deepcopy

import pytest

from tests.auth_support import login
from tests.settings_support import CHANGES, patch


@pytest.mark.parametrize("values", [{key:value} for key,value in CHANGES.items()] + [CHANGES])
def test_settings_leave_external_device_locks_and_consumers_alone(auth_app, auth_client, values):
    # External state is a test double only. No Device_Status schema/service is added.
    locks = {"fan-1": {"source":"manual","until":900}, "light-2":{"source":"manual","until":1200}}
    before = deepcopy(locks)
    class ForbiddenConsumer:
        def __call__(self, *args, **kwargs):
            raise AssertionError("settings must not trigger command/rule/AI/alarm/override")
        def __getattr__(self, name):
            return self
    auth_app.state.manual_overrides = locks
    for name in ("command", "rule", "ai", "suggestion", "alarm"):
        setattr(auth_app.state, name, ForbiddenConsumer())
    token = login(auth_client)["access_token"]
    response = patch(auth_client, token, expected_version=1, **values)
    assert response.status_code == 200
    assert all(response.json()[name] == value for name,value in values.items())
    assert locks == before
    for enabled in (False, True):
        response = patch(auth_client, token, expected_version=response.json()["settings_version"],
                         confirm_override_enabled=enabled)
        assert response.status_code == 200 and response.json()["confirm_override_enabled"] is enabled
        assert locks == before
    from michan_backend.system_settings import repository, service
    # Confirm the product module has no downstream controller dependency wiring.
    assert not any(name in vars(service) or name in vars(repository)
                   for name in ("command_service","rule_engine","ai_service","manual_override_service"))
