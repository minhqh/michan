"""One hundred controlled malformed/duplicate/old proofs cannot regress newer state."""

import copy
import time
from uuid import uuid4

from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


def test_hundred_old_duplicate_conflicting_proofs_preserve_newer_state(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        first = host.http.post(URL, headers=headers, json=body()).json()
        assert first["executed_status"] == "PENDING"
        old = peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        peer.handle(peer.until("control.sync"))
        time.sleep(0.1)
        second = host.http.post(
            URL, headers=headers, json=body(requested_state="OFF")
        ).json()
        assert second["executed_status"] == "PENDING"
        peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        peer.handle(peer.until("control.sync"))
        time.sleep(0.1)
        initial = next(
            d
            for d in host.http.get("/api/v1/devices", headers=headers).json()["items"]
            if d["device_id"] == "fan-01"
        )
        assert (
            initial["confirmed_state"] == "OFF"
            and initial["last_command_id"] == second["cmd_id"]
        )

        def send(proof):
            peer.send(
                {
                    "type": "command.evidence",
                    "schema_version": 2,
                    "gateway_id": "test-gateway",
                    "evidence": proof,
                }
            )

        variants = [
            {},
            {"evidence_id": str(uuid4())},
            {"device_sequence": 999},
            {"original_connection_id": str(uuid4())},
            {"ledger_id": str(uuid4())},
            {"cmd_id": str(uuid4())},
            {"device_id": "servo-01"},
            {
                "intent": "TURN_OFF_FAN",
                "requested_state": "OFF",
                "confirmed_state": "OFF",
            },
            {"source_revision": 2},
            {"gateway_id": "other"},
        ]
        for index in range(100):
            # Two proof envelopes/sequence, bounded to <=20 control frames/s.
            if index % 7 == 0:
                host.command("advance", wall=1, monotonic=1)
            changed = copy.deepcopy(old)
            changed.update(variants[index % len(variants)])
            send(changed)
            if index % len(variants) in (0, 1, 8):
                receipt = peer.until("command.receipt")
                assert receipt["disposition"] in {"DUPLICATE", "CONFLICT"}
            send(old)
            assert peer.until("command.receipt")["disposition"] == "DUPLICATE"
        final = next(
            d
            for d in host.http.get("/api/v1/devices", headers=headers).json()["items"]
            if d["device_id"] == "fan-01"
        )
        assert final == initial
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM command_evidence")) == 2
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM commands WHERE executed_status='SUCCEEDED'"
                    )
                )
                == 2
            )
            assert (
                connection.scalar(text("SELECT COUNT(*) FROM command_diagnostics"))
                >= 80
            )
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM device_controls WHERE active_cmd_id IS NOT NULL"
                    )
                )
                == 0
            )
    finally:
        peer.close()
