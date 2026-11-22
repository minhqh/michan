"""Recommendation admission through real HTTP/WebSocket and the existing simulated peer."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from michan_backend.automation.models import Suggestion
from michan_backend.commands.models import Command
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_core_transport import eventually
from tests.recommender_support import item, response


def test_group_second_action_block_rolls_back_every_command(gateway_host, db_sessions, db_engine):
    host = gateway_host
    peer = CommandPeer(host, version=3, alert="ACTIVE")
    try:
        wait_sync(db_engine)
        peer.handle(peer.until("alarm.desired"))
        h = host.login()
        eventually(lambda: host.http.get("/api/v1/alerts", headers=h).json(),
                   lambda body: body.get("alarm_output", {}).get("delivery_status") == "UNSUPPORTED")
        assert host.command("recommendation", payload=response(item("ACTION_SCENARIO")))["ok"]
        suggestion = host.http.get("/api/v1/suggestions", headers=h).json()["items"][0]
        url = "/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision"
        answer = host.http.post(url, headers=h, json={"decision": "CONFIRM"})
        assert answer.status_code == 409 and answer.json()["code"] == "PRIORITY_BLOCKED", answer.text
        with db_sessions() as session:
            assert session.scalar(select(func.count()).select_from(Command)) == 0
            assert session.get(Suggestion, suggestion["suggestion_id"]).status == "PENDING"
        # Failed group reservations must all be released.
        assert host.command("command_capacity", mode="fill")["held"] == 8
        host.command("command_capacity", mode="release")
    finally:
        peer.close()


@pytest.mark.parametrize("extend", [True, False])
def test_concurrent_group_confirmation_is_once(gateway_host, db_sessions, db_engine, extend):
    host = gateway_host
    peer = CommandPeer(host, version=3)
    try:
        wait_sync(db_engine)
        peer.handle(peer.until("alarm.desired"))
        h = host.login()
        assert host.http.patch("/api/v1/system-settings", headers=h,
            json={"expected_version": 1, "confirm_override_enabled": extend}).status_code == 200
        eventually(lambda: host.http.get("/api/v1/alerts", headers=h).json(),
                   lambda body: body.get("alarm_output", {}).get("delivery_status") == "UNSUPPORTED")
        host.command("recommendation", payload=response(item("ACTION_SCENARIO")))
        group = host.http.get("/api/v1/suggestions", headers=h).json()["items"][0]
        url = "/api/v1/suggestions/" + group["suggestion_id"] + "/decision"
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: host.http.post(url, headers=h, json={"decision": "CONFIRM"}), range(2)))
        assert all(a.status_code == 200 for a in answers), [a.text for a in answers]
        assert answers[0].json() == answers[1].json()
        frames = [peer.until("command.execute"), peer.until("command.execute")]
        for frame in frames:
            assert frame["command_source"] == "SUGGESTION_CONFIRM"
            assert (frame["manual_override_until"] is not None) == extend
            peer.evidence(frame)
            assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        with db_sessions() as session:
            commands = session.scalars(select(Command)).all()
            assert len(commands) == 2 and all(c.command_source == "RECOMMENDER" for c in commands)
            assert all(c.executed_status == "SUCCEEDED" for c in commands)
    finally:
        peer.close()
