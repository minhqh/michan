"""Real HTTP/WS checks for command peers, automation and alert liveness."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


def eventually(read, predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while True:
        value = read()
        if predicate(value):
            return value
        assert time.monotonic() < deadline, value
        time.sleep(0.15)


@pytest.mark.parametrize("extend_lock", [False, True])
def test_v3_concurrent_confirm_once_with_current_lock_setting(
    gateway_host, db_engine, dashboard, fake_clock, extend_lock
):
    host = gateway_host
    dashboard.record_confirmed(
        {
            "device_id": "fan-01",
            "state": "OFF",
            "observed_at": fake_clock.utcnow(),
            "last_command_id": None,
            "manual_override_until": None,
            "source_revision": 1,
            "source_kind": "DRAFT_MOCK",
        }
    )
    peer = CommandPeer(host, version=3)
    try:
        wait_sync(db_engine)
        h = host.login()
        peer.handle(peer.until("alarm.desired"))
        eventually(
            lambda: host.http.get("/api/v1/alerts", headers=h).json(),
            lambda v: (
                v.get("alarm_output")
                and v["alarm_output"]["delivery_status"] == "UNSUPPORTED"
            ),
        )
        settings = host.http.patch(
            "/api/v1/system-settings",
            headers=h,
            json={"expected_version": 1, "confirm_override_enabled": extend_lock},
        )
        assert settings.status_code == 200, settings.text
        from datetime import UTC, datetime

        event = {
            "type": "telemetry.event",
            "schema_version": 3,
            "gateway_id": "test-gateway",
            "event_id": str(uuid4()),
            "sensor_id": "dht-01",
            "measured_at": datetime.now(UTC).isoformat(),
            "is_replay": False,
            "measurements": {"temperature": 33, "humidity": 50},
        }
        peer.send(event)
        result = peer.until("telemetry.result")
        assert result["disposition"] == "ACCEPTED", result
        suggestion = host.http.get("/api/v1/suggestions", headers=h).json()["items"][0]
        url = "/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision"
        with ThreadPoolExecutor(2) as pool:
            responses = list(
                pool.map(
                    lambda _: host.http.post(
                        url, headers=h, json={"decision": "CONFIRM"}
                    ),
                    range(2),
                )
            )
        accepted = responses[0]
        assert accepted.status_code == 200, accepted.text
        assert (
            responses[1].status_code == 200 and responses[1].json() == accepted.json()
        )
        frame = peer.until("command.execute")
        assert frame["command_source"] == "SUGGESTION_CONFIRM"
        assert (frame["manual_override_until"] is not None) == extend_lock
        peer.evidence(frame)
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        again = host.http.post(url, headers=h, json={"decision": "CONFIRM"})
        assert again.json()["cmd_id"] == accepted.json()["cmd_id"]
        device = next(
            d
            for d in host.http.get("/api/v1/devices", headers=h).json()["items"]
            if d["device_id"] == "fan-01"
        )
        assert (
            device["manual_override_until"] == frame["manual_override_until"]
            and device["confirmed_state"] == "ON"
        )
        from sqlalchemy import text

        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1
    finally:
        peer.close()


def test_v3_auto_then_manual_lock_blocks_new_rule(
    gateway_host, db_engine, dashboard, fake_clock
):
    from datetime import UTC, datetime

    from sqlalchemy import text

    host = gateway_host
    dashboard.record_confirmed(
        {
            "device_id": "fan-01",
            "state": "OFF",
            "observed_at": fake_clock.utcnow(),
            "last_command_id": None,
            "manual_override_until": None,
            "source_revision": 1,
            "source_kind": "DRAFT_MOCK",
        }
    )
    peer = CommandPeer(host, version=3)
    try:
        wait_sync(db_engine)
        h = host.login()
        peer.handle(peer.until("alarm.desired"))
        eventually(
            lambda: host.http.get("/api/v1/alerts", headers=h).json(),
            lambda v: (
                v.get("alarm_output")
                and v["alarm_output"]["delivery_status"] == "UNSUPPORTED"
            ),
        )
        response = host.http.patch(
            "/api/v1/system-settings",
            headers=h,
            json={"expected_version": 1, "automation_mode": "Auto"},
        )
        assert response.status_code == 200, response.text

        def hot():
            peer.send(
                {
                    "type": "telemetry.event",
                    "schema_version": 3,
                    "gateway_id": "test-gateway",
                    "event_id": str(uuid4()),
                    "sensor_id": "dht-01",
                    "measured_at": datetime.now(UTC).isoformat(),
                    "is_replay": False,
                    "measurements": {"temperature": 34, "humidity": 50},
                }
            )

        hot()
        # Either scheduler lane may finish first; capture both messages.
        received = {}
        while not {"command.execute", "telemetry.result"} <= received.keys():
            frame = peer.receive()
            if frame["type"] in {"command.execute", "telemetry.result"}:
                received[frame["type"]] = frame
            else:
                peer.handle(frame)
        automatic = received["command.execute"]
        assert received["telemetry.result"]["disposition"] == "ACCEPTED"
        assert (
            automatic["command_source"] == "TEMP_RULE"
            and automatic["manual_override_until"] is None
        )
        peer.evidence(automatic)
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        manual = host.http.post(
            "/api/v1/commands",
            headers=h,
            json={
                "client_request_id": str(uuid4()),
                "device_id": "fan-01",
                "requested_state": "OFF",
            },
        )
        assert manual.status_code == 202, manual.text
        frame = peer.until("command.execute")
        assert frame["command_source"] == "UI_BUTTON" and frame["manual_override_until"]
        peer.evidence(frame)
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        hot()
        assert peer.until("telemetry.result")["disposition"] == "ACCEPTED"
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 2
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM suggestions WHERE status='AUTO_DISPATCHED'"
                    )
                )
                == 1
            )
        assert (
            next(
                d
                for d in host.http.get("/api/v1/devices", headers=h).json()["items"]
                if d["device_id"] == "fan-01"
            )["confirmed_state"]
            == "OFF"
        )
    finally:
        peer.close()


def test_gateway_offline_alert_lifecycle_over_socket(gateway_host):
    host = gateway_host
    h = host.login()
    with host.connect() as socket:
        assert json.loads(socket.recv())["type"] == "connection.ready"
    active = eventually(
        lambda: host.http.get("/api/v1/alerts", headers=h).json(),
        lambda r: any(a["kind"] == "GATEWAY_OFFLINE" for a in r["items"]),
    )
    old = next(a["alert_id"] for a in active["items"] if a["kind"] == "GATEWAY_OFFLINE")
    with host.connect() as socket:
        assert json.loads(socket.recv())["type"] == "connection.ready"
        eventually(
            lambda: host.http.get("/api/v1/alerts", headers=h).json(),
            lambda r: not any(a["kind"] == "GATEWAY_OFFLINE" for a in r["items"]),
        )
        assert any(
            a["alert_id"] == old and a["status"] == "RESOLVED"
            for a in host.http.get("/api/v1/alerts?status=RESOLVED", headers=h).json()[
                "items"
            ]
        )
