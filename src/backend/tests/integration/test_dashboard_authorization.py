"""Authorization and request admission for dashboard reads."""

from types import SimpleNamespace

import pytest

from michan_backend.common.errors import Problem
from michan_backend.identity.security import token_digest
from tests.auth_support import login

READS = ["gateways", "devices", "latest", "history"]


@pytest.mark.parametrize("method", READS)
@pytest.mark.parametrize("username", ["Minh", "Nhà"])
def test_authenticated_reads_revalidate_revocation_after_admission(
    dashboard, auth_client, auth_app, accounts, method, username
):
    credentials = login(auth_client, username)
    token = credentials["access_token"]
    # Real identity admission lookup, followed by a committed role change that revokes sessions.
    principal = auth_app.state.identity.authenticate(token)
    assert getattr(dashboard, method)(digest=token_digest(token))["items"] is not None
    admin_token = login(auth_client)["access_token"]
    if principal.role == "ADMIN":
        # Keep another administrator so the existing last-admin policy is respected.
        auth_app.state.identity.change_role(admin_token, accounts["home"], "ADMIN")
    auth_app.state.identity.change_role(
        admin_token,
        principal.user_id,
        "HOME_USER" if principal.role == "ADMIN" else "ADMIN",
    )
    with pytest.raises(Problem, match="SESSION_INVALID"):
        getattr(dashboard, method)(digest=token_digest(token))


@pytest.mark.parametrize("method", READS)
def test_service_requires_explicit_valid_digest_and_rechecks_allowed_role(
    dashboard, method, monkeypatch
):
    read = getattr(dashboard, method)
    with pytest.raises(TypeError):
        read()
    for digest in (None, "", "unknown-session"):
        with pytest.raises(Problem, match="SESSION_INVALID"):
            read(digest=digest)
    # Defensive role check: even if admission supplied a stale allowed role, service rechecks it.
    # A normal role change uses the real revocation test above; the persisted enum stays unchanged.
    monkeypatch.setattr(
        "michan_backend.dashboard.service.valid_session",
        lambda *args: (None, SimpleNamespace(role="UNAUTHORIZED", user_id="changed")),
    )
    with pytest.raises(Problem, match="FORBIDDEN"):
        read(digest="previously-admitted-digest")


@pytest.mark.parametrize("admitted", [False, True])
def test_prepared_handler_preserves_admission_before_duplicate_query_validation(
    dashboard, auth_client, auth_app, monkeypatch, admitted
):
    import asyncio

    from starlette.requests import Request

    from michan_backend.dashboard import router

    token = login(auth_client)["access_token"]
    auth_app.state.dashboard = dashboard
    calls = []

    async def admission(request, operation, *, allowed_roles):
        calls.append(operation)
        assert allowed_roles == {"ADMIN", "HOME_USER"}
        if not admitted:
            raise Problem("RATE_LIMITED", retry_after=1)
        return auth_app.state.identity.authenticate(token), token

    monkeypatch.setattr(router, "admit_request", admission)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    request = Request(
        {"type": "http", "app": auth_app, "query_string": b"page_size=1&page_size=2"},
        receive,
    )
    with pytest.raises(
        Problem, match="VALIDATION_ERROR" if admitted else "RATE_LIMITED"
    ):
        asyncio.run(router.get_sensor_logs(request))
    assert calls == ["listSensorLogs"]


def test_prepared_handler_revalidates_after_admission_without_mounting_route(
    dashboard, auth_client, auth_app, monkeypatch
):
    import asyncio

    from starlette.requests import Request

    from michan_backend.dashboard import router

    token = login(auth_client)["access_token"]
    auth_app.state.dashboard = dashboard

    async def admission(request, operation, *, allowed_roles):
        principal = auth_app.state.identity.authenticate(token)
        auth_app.state.identity.logout(token)
        return principal, token

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    monkeypatch.setattr(router, "admit_request", admission)
    request = Request({"type": "http", "app": auth_app, "query_string": b""}, receive)
    with pytest.raises(Problem, match="SESSION_INVALID"):
        asyncio.run(router.get_sensor_logs(request))
