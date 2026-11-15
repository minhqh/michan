"""Acceptance linearization and the marker/socket gap, using private process barriers."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_gateway_backpressure import entered


def test_no_response_or_send_before_acceptance_commit(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("fault", target="sql", mode="block", code="command_dispatches")
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(host.http.post, URL, headers=headers, json=body())
            try:
                entered(host, "sql")
                assert not pending.done()
                with db_engine.connect() as connection:
                    assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0
                    assert (
                        connection.scalar(
                            text(
                                "SELECT SUM(last_accepted_sequence) FROM device_controls"
                            )
                        )
                        == 0
                    )
                assert not any(
                    s["type"] == "command.execute"
                    for s in host.command("metrics")["send"]["starts"]
                )
            finally:
                host.command("fault", target="sql", mode="clear")
            assert pending.result(10).status_code == 202
    finally:
        host.command("fault", target="sql", mode="clear")
        peer.close()


def test_expiry_between_marker_and_socket_keeps_unknown(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("freeze", utc=datetime.now(UTC).isoformat())
        host.command("fault", target="command_after_marker", mode="block")
        response = host.http.post(URL, headers=headers, json=body())
        assert response.status_code == 202
        entered(host, "command_after_marker")
        with db_engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT phase FROM command_dispatches"))
                == "MAY_HAVE_SENT"
            )
        host.command("advance", wall=5, monotonic=5)
        host.command("fault", target="command_after_marker", mode="clear")
        deadline = time.monotonic() + 5
        while True:
            result = host.http.get(
                URL + "/" + response.json()["cmd_id"], headers=headers
            ).json()
            if result["executed_status"] == "UNKNOWN":
                break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert result["dispatch_started_at"] is not None and result["sent_at"] is None
        assert result["override_at_accept"] == response.json()["override_at_accept"]
        assert not any(
            s["type"] == "command.execute"
            for s in host.command("metrics")["send"]["starts"]
        )
    finally:
        host.command("fault", target="command_after_marker", mode="clear")
        peer.close()


def test_ack_commits_before_send_callback_without_downgrade(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("fault", target="send_after", mode="block", code="command.execute")
        response = host.http.post(URL, headers=headers, json=body())
        assert response.status_code == 202
        peer.evidence(peer.until("command.execute"))
        entered(host, "send_after")
        deadline = time.monotonic() + 4
        while True:
            result = host.http.get(
                URL + "/" + response.json()["cmd_id"], headers=headers
            ).json()
            if result["executed_status"] == "SUCCEEDED":
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert result["sent_at"] is None
        host.command("fault", target="send_after", mode="clear")
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        result2 = host.http.get(URL + "/" + result["cmd_id"], headers=headers).json()
        assert (
            result2["executed_status"] == "SUCCEEDED" and result2["result_version"] == 3
        )
        assert result2["ack_received_at"] == result["ack_received_at"]
        assert result2["override_at_accept"] == result["override_at_accept"]
    finally:
        host.command("fault", target="send_after", mode="clear")
        peer.close()
