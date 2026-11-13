from tests.auth_support import business_snapshot
from tests.dashboard_support import dashboard_state


def test_internal_reads_preserve_every_table(dashboard, db_engine):
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    assert dashboard.trusted_gateways()["items"]
    assert dashboard.trusted_devices()["items"]
    assert dashboard.trusted_devices(gateway_id="absent") == {"items": []}
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


def test_ingestion_cannot_change_controls(dashboard, db_engine, fake_clock):
    from datetime import timedelta

    from sqlalchemy import select

    from michan_backend.dashboard import models
    from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
    from tests.dashboard_support import event

    tables = (SystemSettings.__table__, GatewaySyncState.__table__, models.DeviceConfirmedObservation.__table__)

    def state():
        with db_engine.connect() as c:
            return [c.execute(select(t)).all() for t in tables]

    assert dashboard.record_confirmed({
        "device_id": "servo-01", "state": "OPEN", "observed_at": fake_clock.utcnow(),
        "source_kind": "DRAFT_MOCK", "source_revision": 1, "last_command_id": "mock-command",
        "manual_override_until": fake_clock.utcnow() + timedelta(minutes=30),
    }) == "RECORDED"
    before = state()
    packets = [
        event(fake_clock),
        event(fake_clock),
        event(fake_clock, measurements={}),
        event(fake_clock, "partial", measurements={"temperature": 25}),
        event(fake_clock, "all-null", measurements={}),
        event(fake_clock, "replay", is_replay=True),
        event(fake_clock, "rejected", sensor_id="absent"),
    ]
    expected = ["ACCEPTED", "DUPLICATE", "EVENT_ID_CONFLICT", "ACCEPTED",
                "ACCEPTED", "ACCEPTED", "UNKNOWN_ID"]
    for packet, disposition in zip(packets, expected, strict=True):
        assert dashboard.ingest(packet)["disposition"] == disposition
        assert state() == before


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
        dashboard.latest,
        dashboard.history,
    ):
        with pytest.raises(Problem, match="SESSION_INVALID"):
            read(digest=token_digest(token))
