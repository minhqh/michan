"""Scoped core flow smoke: real auth/DB and explicit fake adapters."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from michan_backend.commands.models import Command
from michan_backend.dashboard.ingestion import prepare_ingestion
from michan_backend.voice.models import VoiceRequest
from tests.auth_support import bearer, login


def headers(client):
    return bearer(login(client)["access_token"])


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
