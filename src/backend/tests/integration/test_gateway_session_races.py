import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from websockets.exceptions import ConnectionClosed

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_backpressure import entered, wait_ready_queued

pytestmark = pytest.mark.gateway_transport


def test_new_session_survives_old_close_and_old_receipt(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as old:
        frames(old)
        with host.connect() as new:
            _, snapshot = frames(new)
            with pytest.raises(ConnectionClosed) as closed:
                while True:
                    old.recv(timeout=10)
            assert closed.value.rcvd.code == 4001
            old.close()
            new.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                                 "gateway_id": "test-gateway", "config_version": snapshot["config_version"]}))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                sync = host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]
                if sync["status"] == "SYNCED":
                    break
                time.sleep(0.05)
            assert sync["status"] == "SYNCED"
            assert host.http.get("/api/v1/gateways", headers=headers).json()["items"][0]["connection"]["status"] == "ONLINE"


def test_queued_old_event_is_not_admitted_after_replacement(gateway_host):
    host = gateway_host
    with host.connect() as old:
        frames(old)
        host.command("fault", target="transaction", mode="block")
        old.send(json.dumps(event("admitted-A")))
        entered(host, "transaction")
        old.send(json.dumps(event("queued-A")))
        with ThreadPoolExecutor(1) as pool:
            def replacement():
                socket = host.connect()
                frames(socket)
                return socket
            future = pool.submit(replacement)
            try:
                wait_ready_queued(host)
                assert not future.done()
            finally:
                host.command("fault", target="transaction", mode="clear")
            new = future.result(10)
        try:
            new.send(json.dumps(event("live-B")))
            assert result(new)["event_id"] == "live-B"
        finally:
            new.close()
    history = host.http.get("/api/v1/sensor-logs", headers=host.login()).json()["items"]
    assert {row["event_id"] for row in history} == {"admitted-A", "live-B"}


@pytest.mark.parametrize("send_early", [False, True])
def test_candidate_disconnect_or_pre_ready_frame_does_not_replace_old(gateway_host, send_early):
    host = gateway_host
    with host.connect() as old:
        frames(old)
        host.command("fault", target="replace", mode="block")
        candidate = host.connect()
        entered(host, "replace")
        try:
            if send_early:
                candidate.send(json.dumps(event("too-early")))
                assert json.loads(candidate.recv(timeout=3))["code"] == "PROTOCOL_STATE"
            candidate.close()
            # A TCP close acknowledgement can precede delivery of ASGI disconnect.
            # Release the worker only after the reader has observed the disconnect.
            deadline = time.monotonic() + 5
            while host.command("barrier", target="replace")["alive"]:
                assert time.monotonic() < deadline, "Candidate disconnect not observed"
                time.sleep(0.01)
        finally:
            host.command("fault", target="replace", mode="clear")
        old.send(json.dumps(event("old-still-current")))
        assert result(old)["disposition"] == "ACCEPTED"
        assert host.command("snapshot")["connection"][0] == "ONLINE"
