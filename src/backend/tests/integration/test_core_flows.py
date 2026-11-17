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


def sensor(app, clock, **changes):
    value = {
        "schema_version": 1,
        "gateway_id": "test-gateway",
        "event_id": str(uuid4()),
        "sensor_id": "dht-01",
        "measured_at": clock.utcnow().isoformat(),
        "is_replay": False,
        "measurements": {"temperature": 33, "humidity": 60},
    } | changes
    return app.state.automation.ingest(prepare_ingestion(value, clock.utcnow())), value


def test_rule_suggestion_replay_decline_expiry(
    auth_client, auth_app, dashboard, fake_clock, db_sessions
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
    result, event = sensor(auth_app, fake_clock)
    assert result["disposition"] == "ACCEPTED", result
    result, _ = sensor(auth_app, fake_clock, **event)
    assert result["disposition"] == "DUPLICATE"
    result, _ = sensor(auth_app, fake_clock, is_replay=True, event_id=str(uuid4()))
    rows = auth_client.get("/api/v1/suggestions", headers=h).json()["items"]
    assert len(rows) == 1, rows
    url = "/api/v1/suggestions/" + rows[0]["suggestion_id"] + "/decision"
    response = auth_client.post(
        url, headers=h, json={"text": "kh\u00f4ng \u0111\u1ed3ng \u00fd"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "DECLINED"
    assert (
        auth_client.post(url, headers=h, json={"decision": "DECLINE"}).json()
        == response.json()
    )
    assert (
        auth_client.post(url, headers=h, json={"decision": "CONFIRM"}).status_code
        == 409
    )
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(Command)) == 0


def test_alert_security_fault_recovery(auth_client, auth_app, dashboard, fake_clock):
    h = headers(auth_client)
    r = auth_client.patch(
        "/api/v1/system-settings",
        headers=h,
        json={"expected_version": 1, "away_mode": True},
    )
    assert r.status_code == 200, r.text
    result, _event = sensor(
        auth_app, fake_clock, sensor_id="reed-01", measurements={"door_open": 1}
    )
    assert result["disposition"] == "ACCEPTED", result
    active = auth_client.get("/api/v1/alerts", headers=h).json()
    assert [a["kind"] for a in active["items"]] == ["SECURITY"], active
    assert active["alarm_output"]["desired"] == "ACTIVE"
    fake_clock.advance(wall_seconds=1, monotonic_ns=1000000000)
    result, _ = sensor(
        auth_app, fake_clock, sensor_id="reed-01", measurements={"door_open": 0}
    )
    assert result["disposition"] == "ACCEPTED"
    assert auth_client.get("/api/v1/alerts", headers=h).json()["items"] == []
    sensor(auth_app, fake_clock, measurements={"temperature": -999, "humidity": 60})
    assert (
        auth_client.get("/api/v1/alerts", headers=h).json()["items"][0]["kind"]
        == "SENSOR_FAULT"
    )
    fake_clock.advance(wall_seconds=1, monotonic_ns=1000000000)
    sensor(auth_app, fake_clock, measurements={"temperature": 22, "humidity": 60})
    assert auth_client.get("/api/v1/alerts", headers=h).json()["items"] == []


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


def test_alert_replay_and_old_close_cannot_resolve_security(
    auth_client, auth_app, dashboard, fake_clock
):
    h = headers(auth_client)
    assert (
        auth_client.patch(
            "/api/v1/system-settings",
            headers=h,
            json={"expected_version": 1, "away_mode": True},
        ).status_code
        == 200
    )
    _, original = sensor(
        auth_app, fake_clock, sensor_id="reed-01", measurements={"door_open": 1}
    )
    fake_clock.advance(wall_seconds=1, monotonic_ns=1_000_000_000)
    sensor(
        auth_app,
        fake_clock,
        sensor_id="reed-01",
        measurements={"door_open": 0},
        is_replay=True,
    )
    sensor(
        auth_app,
        fake_clock,
        sensor_id="reed-01",
        measurements={"door_open": 0},
        measured_at=original["measured_at"],
    )
    active = auth_client.get("/api/v1/alerts", headers=h).json()["items"]
    assert len(active) == 1 and active[0]["kind"] == "SECURITY"
    fake_clock.advance(wall_seconds=1, monotonic_ns=1_000_000_000)
    sensor(auth_app, fake_clock, sensor_id="reed-01", measurements={"door_open": 0})
    assert auth_client.get("/api/v1/alerts", headers=h).json()["items"] == []


def test_auto_recommendation_door_stays_pending_and_fan_off_loses_to_hot_rule(
    auth_client, auth_app, dashboard, fake_clock, db_sessions
):
    h = headers(auth_client)
    assert (
        auth_client.patch(
            "/api/v1/system-settings",
            headers=h,
            json={"expected_version": 1, "automation_mode": "Auto"},
        ).status_code
        == 200
    )
    dashboard.record_confirmed(
        {
            "device_id": "fan-01",
            "state": "ON",
            "observed_at": fake_clock.utcnow(),
            "last_command_id": None,
            "manual_override_until": None,
            "source_revision": 1,
            "source_kind": "DRAFT_MOCK",
        }
    )
    sensor(auth_app, fake_clock)

    def recommend(device, intent):
        return auth_app.state.commands.commit(
            lambda session, resources: auth_app.state.automation.suggest(
                session,
                resources,
                device_id=device,
                intent=intent,
                source="RECOMMENDER",
                trigger=str(uuid4()),
            )
        )

    door = recommend("servo-01", "OPEN_DOOR")
    assert door.status == "PENDING" and door.cmd_id is None
    fan = recommend("fan-01", "TURN_OFF_FAN")
    assert (
        fan.status == "SKIPPED"
        and fan.reason == "POLICY_BLOCKED"
        and fan.cmd_id is None
    )
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(Command)) == 0
