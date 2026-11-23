"""Backend safety contracts using explicit mock inputs, separate from real hardware."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from michan_backend.automation.models import Suggestion
from michan_backend.commands.models import Command, CommandEvidence
from michan_backend.dashboard.ingestion import prepare_ingestion
from michan_backend.dashboard.models import SensorEvent
from michan_backend.recommender.history import read_history
from tests.dashboard_support import event
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_core_transport import eventually


@pytest.mark.gateway_mock
@pytest.mark.parametrize("case", ["replay", "old", "queue-delayed"])
def test_stale_or_replayed_hot_samples_never_create_new_actions(
    auth_app, dashboard, fake_clock, db_sessions, case
):
    dashboard.record_confirmed({"device_id": "fan-01", "state": "OFF",
        "observed_at": fake_clock.utcnow(), "last_command_id": None,
        "manual_override_until": None, "source_revision": 1, "source_kind": "DRAFT_MOCK"})
    value = event(fake_clock, measurements={"temperature": 40, "humidity": 50})
    if case == "replay":
        value["is_replay"] = True
    if case == "old":
        value["measured_at"] = (fake_clock.utcnow() - timedelta(seconds=31)).isoformat()
    attempt = prepare_ingestion(value, fake_clock.utcnow())
    if case == "queue-delayed":
        fake_clock.advance(wall_seconds=31, monotonic_ns=31_000_000_000)
    result = auth_app.state.automation.ingest(attempt)
    assert result["disposition"] == "ACCEPTED"
    with db_sessions() as session:
        assert len(session.scalars(select(SensorEvent)).all()) == 1
        assert session.scalars(select(Suggestion)).all() == []
        assert session.scalars(select(Command)).all() == []


@pytest.mark.gateway_transport
@pytest.mark.parametrize("quality", ["TRUSTED", "ABSENT"])
def test_ack_without_source_time_settles_but_never_invents_ai_history(
    gateway_host, db_engine, db_sessions, quality
):
    host = gateway_host
    peer = CommandPeer(host, version=3)
    try:
        wait_sync(db_engine)
        peer.handle(peer.until("alarm.desired"))
        headers = host.login()
        eventually(lambda: host.http.get("/api/v1/alerts", headers=headers).json(),
                   lambda b: b["alarm_output"]["delivery_status"] == "UNSUPPORTED")
        result = host.http.post("/api/v1/commands", headers=headers,
            json={"client_request_id": str(uuid4()), "device_id": "fan-01", "requested_state": "ON"})
        assert result.status_code == 202, result.text
        execute = peer.until("command.execute")
        now = datetime.now(UTC).isoformat()
        proof = {key: execute[key] for key in (
            "cmd_id", "gateway_id", "device_id", "device_sequence", "original_connection_id",
            "intent", "requested_state")}
        proof.update(evidence_id=str(uuid4()), ledger_id=peer.ledger, kind="MICROBIT_ACK",
                     source_revision=1, outcome="APPLIED", confirmed_state="ON", error_code=None,
                     applied_at=None, gateway_ack_received_at=now, clock_quality=quality,
                     durably_stored_at=now, stored_manual_override_until=execute["manual_override_until"])
        peer.send({"type": "command.evidence", "gateway_id": "test-gateway", "evidence": proof})
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        command = host.http.get("/api/v1/commands/" + execute["cmd_id"], headers=headers).json()
        assert command["executed_status"] == "SUCCEEDED"
        device = next(d for d in host.http.get("/api/v1/devices", headers=headers).json()["items"]
                      if d["device_id"] == "fan-01")
        assert device["last_updated_source"] == "BACKEND_RECEIVED"
        with db_sessions() as session:
            evidence = session.scalar(select(CommandEvidence))
            assert evidence.applied_at is None and evidence.original_received_at is not None
            assert read_history(session, datetime.now(UTC)) == []
    finally:
        peer.close()
