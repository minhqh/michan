import json
import time

import pytest

from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def patch(host, headers, threshold):
    current = host.http.get("/api/v1/system-settings", headers=headers).json()
    response = host.http.patch("/api/v1/system-settings", headers=headers,
                               json={"expected_version": current["settings_version"], "temperature_threshold": threshold})
    assert response.status_code == 200
    return response.json()


def snapshot(socket):
    while True:
        value = json.loads(socket.recv(timeout=7))
        if value["type"] == "settings.snapshot":
            return value
        if value["type"] == "heartbeat.request":
            socket.send(json.dumps(dict(value, type="heartbeat.response")))


def test_latest_retry_and_receipt_are_independent(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        _, first = frames(socket)
        started = time.monotonic()
        retried = snapshot(socket)
        assert retried == first
        assert 4.8 <= time.monotonic() - started <= 6.5
        patch(host, headers, 33)
        newest = patch(host, headers, 34)
        while True:
            current = snapshot(socket)
            if current["config_version"] == newest["gateway_sync"]["desired_gateway_version"]:
                break
        assert current["settings"]["temperature_threshold"] == 34
        assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"] == "PENDING"
        socket.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                                "gateway_id": "test-gateway", "config_version": current["config_version"]}))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            status = host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"]
            if status == "SYNCED":
                break
            time.sleep(0.05)
        assert status == "SYNCED"


def test_offline_changes_send_latest_only(gateway_host):
    host = gateway_host
    headers = host.login()
    for threshold in (33, 34, 35):
        patch(host, headers, threshold)
    with host.connect() as socket:
        _, value = frames(socket)
        assert value["settings"]["temperature_threshold"] == 35
        assert value["config_version"] == 4


def test_missing_receipt_does_not_block_heartbeat_or_telemetry(gateway_host):
    from tests.contract.test_gateway_telemetry import event, result
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        for index in range(4):
            host.command("advance", monotonic=20)
            while True:
                frame = json.loads(socket.recv(timeout=5))
                if frame["type"] == "heartbeat.request":
                    socket.send(json.dumps(dict(frame, type="heartbeat.response")))
                    break
            socket.send(json.dumps(event(f"pending-settings-{index}")))
            assert result(socket)["disposition"] == "ACCEPTED"
        assert host.command("snapshot")["connection"][0] == "ONLINE"
        assert host.http.get("/api/v1/system-settings", headers=headers).json()["gateway_sync"]["status"] == "PENDING"


def test_lost_notification_recovers_from_durable_latest(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        host.command("fault", target="notify", mode="drop")
        try:
            latest = patch(host, headers, 36)
            started = time.monotonic()
            while True:
                value = snapshot(socket)
                if value["config_version"] == latest["gateway_sync"]["desired_gateway_version"]:
                    break
            assert time.monotonic() - started <= 6
            assert value["settings"]["temperature_threshold"] == 36
        finally:
            host.command("fault", target="notify", mode="clear")


def test_initial_read_delay_does_not_skip_five_second_retry(gateway_host):
    from tests.integration.test_gateway_backpressure import entered
    host = gateway_host
    host.command("fault", target="latest_settings", mode="block")
    with host.connect() as socket:
        assert json.loads(socket.recv(timeout=5))["type"] == "connection.ready"
        try:
            entered(host, "latest_settings")
            # Make the poll deadline precede first-send + retry interval.
            time.sleep(1.25)
        finally:
            host.command("fault", target="latest_settings", mode="clear")
        first = snapshot(socket)
        started = time.monotonic()
        retried = json.loads(socket.recv(timeout=6.5))
        assert retried == first
        assert 4.8 <= time.monotonic() - started <= 6.5
