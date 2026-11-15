"""Scoped core flow smoke: real auth/DB and explicit fake adapters."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from michan_backend.commands.models import Command
from michan_backend.dashboard.ingestion import prepare_ingestion
from michan_backend.voice.adapter import NLPUnavailable
from michan_backend.voice.models import VoiceRequest
from tests.auth_support import bearer, login


class NLP:
    def __init__(self, result=None):
        self.result = result
        self.calls = 0

    def recognize(self, text):
        self.calls += 1
        if self.result is None:
            raise NLPUnavailable()
        return self.result


def headers(client):
    return bearer(login(client)["access_token"])


def test_voice_query_retry_and_conflict(auth_client, auth_app, dashboard, db_sessions):
    auth_app.state.voice.adapter = NLP(("GET_ENV_STATUS", 0.9))
    h = headers(auth_client)
    body = {"client_request_id": str(uuid4()), "text": "environment"}
    first = auth_client.post("/api/v1/voice-commands", json=body, headers=h)
    assert first.status_code == 200, first.text
    assert first.json()["kind"] == "ENV_STATUS"
    assert (
        first.json()["environment"]["items"][0]["quantities"]["temperature"]["value"]
        is None
    )
    again = auth_client.post("/api/v1/voice-commands", json=body, headers=h)
    assert again.json() == first.json()
    assert auth_app.state.voice.adapter.calls == 1
    assert (
        auth_client.post(
            "/api/v1/voice-commands", json=body | {"text": "different"}, headers=h
        ).status_code
        == 409
    )
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(Command)) == 0
        assert session.scalar(select(func.count()).select_from(VoiceRequest)) == 1


@pytest.mark.parametrize(
    "result,expected",
    [
        (("UNKNOWN", 0.95), "VOICE_UNKNOWN"),
        (("TURN_ON_FAN", 0.59), "VOICE_LOW_CONFIDENCE"),
        (None, "VOICE_UNRECOGNIZED"),
    ],
)
def test_voice_rejections_never_create_command(
    auth_client, auth_app, dashboard, db_sessions, result, expected
):
    auth_app.state.voice.adapter = NLP(result)
    text = (
        "b\u1eadt qu\u1ea1t"
        if result
        else "b\u1eadt qu\u1ea1t v\u00e0 t\u1eaft \u0111\u00e8n"
    )
    response = auth_client.post(
        "/api/v1/voice-commands",
        headers=headers(auth_client),
        json={"client_request_id": str(uuid4()), "text": text},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == expected
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(Command)) == 0


def test_frontend_events_auth_subscription_and_cleanup(
    auth_client, auth_app, dashboard
):
    token = login(auth_client)["access_token"]
    with auth_client.websocket_connect(
        "/api/v1/events", headers={"origin": "http://localhost:5173"}
    ) as ws:
        ws.send_json({"type": "authenticate", "access_token": token})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "event_types": ["settings.updated"]})
        assert ws.receive_json()["type"] == "subscribed"
        response = auth_client.patch(
            "/api/v1/system-settings",
            headers=bearer(token),
            json={"expected_version": 1, "away_mode": True},
        )
        assert response.status_code == 200, response.text
        assert ws.receive_json()["type"] == "settings.updated"
    assert not auth_app.state.events.subscribers
