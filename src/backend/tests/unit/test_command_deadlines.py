"""Initial dispatch boundary through real transport and a private worker barrier."""

import asyncio
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


@pytest.mark.parametrize(
    "elapsed,expected", [(4.999, "PENDING"), (5, "REJECTED"), (5.001, "REJECTED")]
)
def test_initial_dispatch_has_strict_five_second_boundary(
    gateway_host, db_engine, elapsed, expected
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("freeze", utc=datetime.now(UTC).isoformat())
        host.command("fault", target="command_dispatch", mode="block")
        response = host.http.post(URL, headers=headers, json=body())
        assert response.status_code == 202
        command = response.json()
        deadline = time.monotonic() + 5
        while not host.command("barrier", target="command_dispatch")["entered"]:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        with db_engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT phase FROM command_dispatches"))
                == "NEVER_STARTED"
            )
        host.command("advance", monotonic=elapsed, wall=elapsed)
        host.command("fault", target="command_dispatch", mode="clear")
        if expected == "PENDING":
            assert peer.until("command.execute")["cmd_id"] == command["cmd_id"]
        else:
            deadline = time.monotonic() + 5
            while True:
                result = host.http.get(
                    URL + "/" + command["cmd_id"], headers=headers
                ).json()
                if result["executed_status"] == expected:
                    break
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert result["override_at_accept"] == command["override_at_accept"]
            assert result["dispatch_started_at"] is None
            assert not any(
                s["type"] == "command.execute"
                for s in host.command("metrics")["send"]["starts"]
            )
    finally:
        host.command("fault", target="command_dispatch", mode="clear")
        peer.close()


def test_writer_rechecks_after_marker_before_socket_initiation():
    from michan_backend.gateway.scheduler import SocketWriter

    async def scenario():
        calls = []

        class Socket:
            async def send_text(self, value):
                calls.append(value)

        writer = SocketWriter()

        async def prepare():
            assert writer.lock.locked()
            return {"type": "command.execute"}

        assert not await writer.send_command(Socket(), prepare, lambda payload: False)
        assert calls == [] and writer.active == 0

    asyncio.run(scenario())
