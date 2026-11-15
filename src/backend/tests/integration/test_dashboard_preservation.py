from tests.auth_support import business_snapshot
from tests.dashboard_support import dashboard_state


def test_internal_reads_preserve_every_table(dashboard, db_engine):
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    assert dashboard.trusted_gateways()["items"]
    assert dashboard.trusted_devices()["items"]
    assert dashboard.trusted_devices(gateway_id="absent") == {"items": []}
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


def test_all_reads_revalidate_revoked_session(dashboard, auth_client, auth_app):
    import pytest

    from michan_backend.common.errors import Problem
    from michan_backend.identity.security import token_digest
    from tests.auth_support import login

    token = login(auth_client)["access_token"]
    assert auth_app.state.identity.authenticate(token)
    auth_app.state.identity.logout(token)
    for read in (
        dashboard.gateways,
        dashboard.devices,
    ):
        with pytest.raises(Problem, match="SESSION_INVALID"):
            read(digest=token_digest(token))
