"""US1-AS1/2/5: real HTTP→WS→original ACK, test peer has no durable claim."""

import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body, validate
from tests.fakes.command_peer import CommandPeer

pytestmark = pytest.mark.gateway_transport


def wait_sync(db_engine):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with db_engine.connect() as connection:
            if (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM device_controls WHERE bound_ledger_id IS NOT NULL"
                    )
                )
                == 3
                and connection.scalar(
                    text("SELECT COUNT(*) FROM led_alert_observations")
                )
                == 1
            ):
                return
        time.sleep(0.01)
    pytest.fail("Current control sync and fresh LED fixture did not commit")


@pytest.mark.parametrize(
    "device,state",
    [
        ("fan-01", "ON"),
        ("fan-01", "OFF"),
        ("led-01", "ON"),
        ("led-01", "OFF"),
        ("servo-01", "OPEN"),
        ("servo-01", "CLOSED"),
    ],
)
@pytest.mark.parametrize("success", [True, False])
def test_nominal_command_requires_original_ack(
    gateway_host, db_engine, device, state, success
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        response = host.http.post(
            URL, headers=headers, json=body(device_id=device, requested_state=state)
        )
        assert response.status_code == 202
        command = response.json()
        validate(command, "Command")
        assert (
            command["executed_status"] == "PENDING" and command["result_version"] == 1
        )
        assert datetime.fromisoformat(
            command["override_at_accept"]
        ) == datetime.fromisoformat(command["accepted_at"]) + timedelta(minutes=30)
        execute = peer.until("command.execute")
        assert (
            execute["cmd_id"] == command["cmd_id"]
            and execute["requested_state"] == state
        )
        assert datetime.fromisoformat(
            execute["dispatch_started_at"]
        ) < datetime.fromisoformat(command["accepted_at"]) + timedelta(seconds=5)
        assert datetime.fromisoformat(
            execute["execute_before"]
        ) == datetime.fromisoformat(execute["dispatch_started_at"]) + timedelta(
            seconds=10
        )
        devices = host.http.get("/api/v1/devices", headers=headers).json()["items"]
        assert (
            next(d for d in devices if d["device_id"] == device)["confirmed_state"]
            == "UNKNOWN"
        )
        proof = peer.evidence(execute, success=success)
        receipt = peer.until("command.receipt")
        assert (
            receipt["disposition"] == "ACCEPTED"
            and receipt["evidence_id"] == proof["evidence_id"]
        )
        result = host.http.get(URL + "/" + command["cmd_id"], headers=headers)
        validate(result.json(), "Command")
        assert result.json()["executed_status"] == (
            "SUCCEEDED" if success else "FAILED"
        )
        assert result.json()["result_version"] == 3
        devices = host.http.get("/api/v1/devices", headers=headers).json()["items"]
        current = next(d for d in devices if d["device_id"] == device)
        assert current["confirmed_state"] == (state if success else "UNKNOWN")
        assert current["manual_override_until"] == command["override_at_accept"]
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM command_evidence")) == 1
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
