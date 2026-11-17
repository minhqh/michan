from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

from michan_backend.commands.models import Command
from michan_backend.identity.security import token_digest
from tests.auth_support import bearer, login
from tests.integration.test_core_flows import headers, sensor


@pytest.mark.parametrize(
    "path,origin",
    [
        ("/api/v1/events", "https://wrong.example"),
        ("/api/v1/events?access_token=never-accepted", "http://localhost:5173"),
    ],
)
def test_ws_rejects_bad_origin_or_query_token(auth_client, path, origin):
    with (
        pytest.raises(WebSocketDisconnect),
        auth_client.websocket_connect(path, headers={"origin": origin}),
    ):
        pytest.fail("WebSocket was admitted")


def test_ws_invalid_auth_and_subscription_close(auth_client):
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json({"type": "authenticate", "access_token": "invalid"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    token = login(auth_client)["access_token"]
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json({"type": "authenticate", "access_token": token})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "event_types": ["raw.command.text"]})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_ws_command_owner_filter_logout_and_cleanup(auth_client, auth_app, accounts):
    token = login(auth_client, username="Nhà")["access_token"]
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json({"type": "authenticate", "access_token": token})
        assert ws.receive_json()["type"] == "ready"
        auth_app.state.events.publish(
            "command.updated", "other", owner=accounts["admin"]
        )
        auth_app.state.events.publish("command.updated", "mine", owner=accounts["home"])
        event = ws.receive_json()
        assert event["resource_id"] == "mine" and event["data"] == {"refresh": True}
        assert (
            auth_client.post("/api/v1/auth/logout", headers=bearer(token)).status_code
            == 204
        )
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert not auth_app.state.events.subscribers


def test_ws_admin_can_receive_other_owner_command(auth_client, auth_app, accounts):
    token = login(auth_client)["access_token"]
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json({"type": "authenticate", "access_token": token})
        assert ws.receive_json()["type"] == "ready"
        auth_app.state.events.publish(
            "command.updated", "other", owner=accounts["home"]
        )
        assert ws.receive_json()["resource_id"] == "other"


@pytest.mark.parametrize("revoke", [False, True])
def test_voice_concurrent_claim_and_auth_recheck(
    auth_client, auth_app, dashboard, db_sessions, revoke
):
    entered, release = Event(), Event()

    class BlockingNLP:
        calls = 0

        def recognize(self, text):
            self.calls += 1
            entered.set()
            assert release.wait(10)
            return "GET_ENV_STATUS", 0.95

    adapter = BlockingNLP()
    auth_app.state.voice.adapter = adapter
    h = headers(auth_client)
    body = {"client_request_id": str(uuid4()), "text": "xem môi trường"}
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(
            auth_client.post, "/api/v1/voice-commands", headers=h, json=body
        )
        try:
            assert entered.wait(5)
            duplicate = auth_client.post("/api/v1/voice-commands", headers=h, json=body)
            assert (
                duplicate.status_code == 409
                and duplicate.json()["code"] == "VOICE_IN_PROGRESS"
            )
            if revoke:
                assert (
                    auth_client.post("/api/v1/auth/logout", headers=h).status_code
                    == 204
                )
        finally:
            release.set()
        response = first.result(10)
    assert response.status_code == (401 if revoke else 200), response.text
    assert adapter.calls == 1
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(Command)) == 0


def test_expiry_timer_emits_event_without_gateway(
    auth_client, auth_app, dashboard, fake_clock
):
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
    h = headers(auth_client)
    sensor(auth_app, fake_clock)
    suggestion = auth_client.get("/api/v1/suggestions", headers=h).json()["items"][0]
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json(
            {"type": "authenticate", "access_token": h["Authorization"].split()[1]}
        )
        assert ws.receive_json()["type"] == "ready"
        fake_clock.advance(wall_seconds=60, monotonic_ns=60_000_000_000)
        # No GET materializes the expiry: the application lifecycle emits this event.
        value = ws.receive_json()
        assert (
            value["type"] == "suggestion.updated"
            and value["resource_id"] == suggestion["suggestion_id"]
        )
    decision = auth_client.post(
        "/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision",
        headers=h,
        json={"decision": "CONFIRM"},
    )
    assert (
        decision.status_code == 409 and decision.json()["code"] == "SUGGESTION_EXPIRED"
    )


def test_decision_command_rollback_atomic(
    auth_client, auth_app, dashboard, fake_clock, db_sessions, monkeypatch
):
    from michan_backend.automation.models import Suggestion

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
    h = headers(auth_client)
    sensor(auth_app, fake_clock)
    suggestion = auth_client.get("/api/v1/suggestions", headers=h).json()["items"][0]
    admit = auth_app.state.commands.admit

    def fail(*args, **kwargs):
        admit(*args, **kwargs)
        raise RuntimeError("injected rollback")

    monkeypatch.setattr(auth_app.state.commands, "admit", fail)
    with pytest.raises(RuntimeError, match="injected rollback"):
        auth_app.state.automation.decide(
            suggestion["suggestion_id"],
            "CONFIRM",
            digest=token_digest(h["Authorization"].split()[1]),
        )
    with db_sessions() as session:
        assert session.get(Suggestion, suggestion["suggestion_id"]).status == "PENDING"
        assert session.scalar(select(func.count()).select_from(Command)) == 0
