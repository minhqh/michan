import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from websockets.exceptions import ConnectionClosed

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_settings_transport import patch, snapshot

pytestmark = pytest.mark.gateway_transport


def entered(host, target):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if host.command("barrier", target=target)["entered"]:
            return
        time.sleep(0.02)
    raise AssertionError("Barrier not reached")


def test_stalled_send_cancels_before_close_and_new_session(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="send", mode="block")
        patch(host, headers, 33)
        entered(host, "send")
        patch(host, headers, 34)
        patch(host, headers, 35)
        with pytest.raises(ConnectionClosed) as closed:
            while True:
                socket.recv(timeout=7)
        assert closed.value.rcvd.code == 1013
        metrics = host.command("metrics")
        assert metrics["send"]["max_active"] == 1
        assert metrics["send"]["cancelled"] == 1
        assert metrics["send"]["active"] == 0
        host.command("fault", target="send", mode="clear")
    with host.connect() as socket:
        _, latest = frames(socket)
        assert latest["settings"]["temperature_threshold"] == 35


def wait_ready_queued(host):
    deadline = time.monotonic() + 8
    while not host.command("metrics")["ready_pending"]:
        assert time.monotonic() < deadline, "Replacement did not finish authentication"
        time.sleep(0.01)


def test_admitted_transaction_drains_before_replace_and_loop_stays_live(gateway_host):
    host = gateway_host
    with host.connect() as old:
        frames(old)
        host.command("fault", target="transaction", mode="block")
        old.send(json.dumps(event("admitted")))
        entered(host, "transaction")
        with ThreadPoolExecutor(1) as pool:
            def replace():
                socket = host.connect()
                frames(socket)
                return socket
            future = pool.submit(replace)
            try:
                wait_ready_queued(host)
                assert not future.done()
                host.command("advance", monotonic=60)
                start = time.monotonic()
                assert host.command("snapshot")["connection"][0] == "OFFLINE"
                assert time.monotonic() - start < 1
            finally:
                host.command("fault", target="transaction", mode="clear")
            new = future.result(10)
        try:
            new.send(json.dumps(event("admitted", is_replay=True)))
            # Timestamp differs, so same ID must conflict rather than overwrite.
            assert result(new)["disposition"] == "EVENT_ID_CONFLICT"
            assert host.command("snapshot")["connection"][0] == "ONLINE"
        finally:
            new.close()


def test_dirty_settings_reads_latest_after_inflight_send(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="send", mode="block")
        patch(host, headers, 33)
        entered(host, "send")
        patch(host, headers, 34)
        patch(host, headers, 35)
        host.command("fault", target="send", mode="clear")
        assert snapshot(socket)["settings"]["temperature_threshold"] == 33
        assert snapshot(socket)["settings"]["temperature_threshold"] == 35
        assert host.command("metrics")["send"]["max_active"] == 1


def test_blocked_database_saturates_bounded_admission_and_recovers(gateway_host, record_property):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="transaction", mode="block")
        socket.send(json.dumps(event("blocked-first")))
        entered(host, "transaction")
        try:
            for batch in range(8):
                host.command("advance", monotonic=1)
                for index in range(9):
                    try:
                        socket.send(json.dumps(event(f"queued-{batch}-{index}")))
                    except ConnectionClosed:
                        break
                time.sleep(0.03)
            metrics = host.command("metrics")
            assert metrics["credits"] <= 64 and metrics["high_water"] == 64
            record_property("result_credit_high_water", metrics["high_water"])
            with pytest.raises(ConnectionClosed) as closed:
                while True:
                    socket.recv(timeout=10)
            assert closed.value.rcvd.code == 1013
        finally:
            host.command("fault", target="transaction", mode="clear")
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(event("after-backpressure")))
        assert result(socket)["disposition"] == "ACCEPTED"
        assert host.command("metrics")["send"]["max_active"] == 1


def test_settings_read_stall_does_not_block_heartbeat_or_offline(gateway_host):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="latest_settings", mode="block")
        host.command("advance", monotonic=5)
        entered(host, "latest_settings")
        try:
            host.command("advance", monotonic=15)
            request = json.loads(socket.recv(timeout=3))
            assert request["type"] == "heartbeat.request"
            host.command("advance", monotonic=40)
            started = time.monotonic()
            assert host.command("snapshot")["connection"][0] == "OFFLINE"
            assert time.monotonic() - started < 1
        finally:
            host.command("fault", target="latest_settings", mode="clear")
