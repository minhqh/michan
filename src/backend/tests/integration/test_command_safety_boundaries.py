"""Current forwarding authority and evidence commit atomicity."""

import time
from uuid import uuid4

from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


def test_failed_recovery_cannot_consume_new_identity(
    dashboard, auth_client, db_engine, monkeypatch
):
    from michan_backend.common.db import StorageUnavailable
    from tests.auth_support import bearer, login

    headers = bearer(login(auth_client)["access_token"])

    def failed_recovery():
        raise StorageUnavailable()

    monkeypatch.setattr(auth_client.app.state.commands, "recover", failed_recovery)
    response = auth_client.post(URL, headers=headers, json=body())
    assert (
        response.status_code == 503 and response.json()["code"] == "STORAGE_UNAVAILABLE"
    )
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0


def test_wrong_current_sync_binding_does_not_make_ready(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        sync = peer.syncs["fan-01"]
        peer.send(
            {
                "type": "control.applied",
                "schema_version": 2,
                "gateway_id": "test-gateway",
                "device_id": "fan-01",
                "sync_id": str(uuid4()),
                "control_version": sync["control_version"],
                "ledger_id": str(uuid4()),
                "source_revision_floor": 0,
                "stored_manual_override_until": None,
                "clock_status": "TRUSTED",
            }
        )
        time.sleep(0.1)
        with db_engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT bound_ledger_id FROM device_controls WHERE device_id='fan-01'"
                    )
                )
                == peer.ledger
            )
        # Malformed repeated binding cannot replace original ledger or fabricate outcome.
        assert host.http.post(URL, headers=headers, json=body()).status_code == 202
    finally:
        peer.close()


def test_evidence_storage_fault_has_no_receipt_or_partial_terminal(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(URL, headers=headers, json=body()).json()
        execute = peer.until("command.execute")
        host.command("fault", target="sql", mode="error", code="command_evidence")
        proof = peer.evidence(execute)
        frame = peer.until("protocol.error")
        assert frame["code"] in {"STORAGE_UNAVAILABLE", "INTERNAL_ERROR"}
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM command_evidence")) == 0
            assert (
                connection.scalar(
                    text("SELECT COUNT(*) FROM device_confirmed_observations")
                )
                == 0
            )
            assert (
                connection.scalar(text("SELECT executed_status FROM commands"))
                == "PENDING"
            )
            assert (
                connection.scalar(
                    text(
                        "SELECT active_cmd_id FROM device_controls WHERE device_id='fan-01'"
                    )
                )
                == accepted["cmd_id"]
            )
        assert not any(
            s["type"] == "command.receipt"
            for s in host.command("metrics")["send"]["starts"]
        )
        host.command("fault", target="sql", mode="clear")
        peer.send(
            {
                "type": "command.evidence",
                "schema_version": 2,
                "gateway_id": "test-gateway",
                "evidence": proof,
            }
        )
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        assert (
            host.http.get(URL + "/" + accepted["cmd_id"], headers=headers).json()[
                "executed_status"
            ]
            == "SUCCEEDED"
        )
    finally:
        host.command("fault", target="sql", mode="clear")
        peer.close()
