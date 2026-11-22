"""Two real service processes, existing AI artifacts, isolated DB and a simulated peer."""

import asyncio
import os
import secrets
import socket
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from michan_backend.commands.models import Command, DeviceControl
from michan_backend.common.config import Settings
from michan_backend.recommender.client import RecommendClient
from michan_backend.recommender.service import LOCAL_ZONE
from michan_backend.voice.adapter import NLPAdapter
from tests.fakes.command_peer import CommandPeer
from tests.gateway_transport_support import HIDDEN, GatewayHost
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_core_transport import eventually
from tests.recommender_support import successful

AI = Path(__file__).resolve().parents[4] / "src/core-ai/michan-ai"


@pytest.fixture(scope="module")
def real_ai():
    python = AI / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert python.exists(), "Create the separate AI environment from requirements.txt first"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    credential = secrets.token_urlsafe(24)
    process = subprocess.Popen(
        [str(python), "-m", "uvicorn", "src.api.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--no-access-log", "--log-level", "error"],
        cwd=AI, env={**os.environ, "MODEL_NAME": "logistic_regression", "AI_CREDENTIAL": credential},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=HIDDEN,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=url, trust_env=False, timeout=2) as client:
            deadline = time.monotonic() + 45
            while True:
                assert process.poll() is None, "Real model failed to start; no substitute model is allowed"
                try:
                    health = client.get("/health")
                    if health.status_code == 200:
                        assert health.json() == {"status": "ok", "model": "logistic_regression"}
                        break
                except httpx.TransportError:
                    pass
                assert time.monotonic() < deadline, "AI model startup timeout"
                time.sleep(.1)
        yield url, SecretStr(credential)
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_real_model_and_push_to_group_confirmation(
    real_ai, dashboard, database_settings, db_engine, db_sessions, tmp_path
):
    url, secret = real_ai
    credential = secret.get_secret_value()
    settings = Settings(_env_file=None, database_url="sqlite+pysqlite:///unused.db",
                        gateway_id="test-gateway", cors_origins=[], nlp_url=url + "/nlp",
                        recommend_url=url + "/recommend", ai_credential=credential)
    nlp = NLPAdapter(settings)
    actual = {}
    for label, phrase, expected in (
        ("fan_on", "bật quạt", "TURN_ON_FAN"),
        ("negation", "không mở cửa", "UNKNOWN"),
        ("environment", "nhiệt độ hiện tại bao nhiêu", "GET_ENV_STATUS"),
    ):
        intent, confidence = nlp.recognize(phrase)
        actual[label] = {"intent": intent, "confidence": confidence}
        assert intent == expected
        if intent != "UNKNOWN":
            assert confidence >= .6
    print("REAL_AI_MODEL logistic_regression", actual)
    with httpx.Client(base_url=url, trust_env=False) as client:
        assert client.post("/nlp", json={"text": "test"}).status_code == 401
        assert client.post("/recommend", json={"command_history": []}).status_code == 401
        assert client.post("/recommend", headers={"Authorization": "Bearer " + credential},
                           json={"command_history": [{"device_id": "fan-01", "intent": "TURN_ON_FAN",
                                                      "timestamp": "2026-11-10T07:15:00"}]}).status_code == 422
    client = RecommendClient(settings)
    assert asyncio.run(client.recommend([])).status == "COLD_START"

    morning = datetime.now(LOCAL_ZONE).replace(hour=7, minute=15, second=0, microsecond=0)
    with db_sessions.begin() as session:
        for i in range(1, 14):
            at = morning - timedelta(days=i)
            successful(session, at, i, device="servo-01", intent="OPEN_DOOR")
            successful(session, at + timedelta(minutes=1), i)
            successful(session, at + timedelta(hours=5), i, device="led-01", intent="TURN_OFF_LIGHT")
        for control in session.scalars(select(DeviceControl)):
            control.last_accepted_sequence = 13

    host = GatewayHost(database_settings, db_engine, tmp_path)
    host.env.update(NLP_URL=url + "/nlp", RECOMMEND_URL=url + "/recommend", AI_CREDENTIAL=credential)
    peer = None
    try:
        host.start()
        h = host.login()
        # Startup runs the production push scheduler against the real model process.
        listing = eventually(lambda: host.http.get("/api/v1/suggestions", headers=h).json(),
            lambda body: any(r.get("recommendation", {}).get("type") == "ACTION_SCENARIO"
                             for r in body.get("items", [])), seconds=20)
        group = next(r for r in listing["items"] if r["recommendation"]["type"] == "ACTION_SCENARIO")
        assert group["device_id"] is None and group["intent"] is None
        assert {a["device_id"] for a in group["recommendation"]["actions"]} == {"servo-01", "fan-01"}
        with db_sessions() as session:
            from michan_backend.recommender.models import RecommendationRule
            schedules = session.scalars(select(RecommendationRule).where(RecommendationRule.next_due_at.is_not(None))).all()
            assert schedules and all(r.next_due_at > datetime.now(UTC) for r in schedules)
            assert len(session.scalars(select(Command)).all()) == 39
        peer = CommandPeer(host, version=3)
        wait_sync(db_engine)
        peer.handle(peer.until("alarm.desired"))
        eventually(lambda: host.http.get("/api/v1/alerts", headers=h).json(),
                   lambda body: body.get("alarm_output", {}).get("delivery_status") == "UNSUPPORTED")
        decision_url = "/api/v1/suggestions/" + group["suggestion_id"] + "/decision"
        answer = host.http.post(decision_url, headers=h, json={"decision": "CONFIRM"})
        assert answer.status_code == 200, answer.text
        assert len(answer.json()["commands"]) == 2
        frames = [peer.until("command.execute"), peer.until("command.execute")]
        assert {f["device_id"] for f in frames} == {"servo-01", "fan-01"}
        for frame in frames:
            assert frame["command_source"] == "SUGGESTION_CONFIRM"
            assert frame["manual_override_until"] is not None
            peer.evidence(frame)
            assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        again = host.http.post(decision_url, headers=h, json={"decision": "CONFIRM"})
        assert again.json() == answer.json()
        with db_sessions() as session:
            commands = session.scalars(select(Command).where(Command.suggestion_id == group["suggestion_id"])).all()
            assert len(commands) == 2
            assert all(c.command_source == "RECOMMENDER" and c.approval_mode == "CONFIRMED"
                       and c.user_id == answer.json()["decided_by"] and c.executed_status == "SUCCEEDED"
                       for c in commands)
        voice = host.http.post("/api/v1/voice-commands", headers=h,
            json={"client_request_id": str(uuid4()), "text": "xem môi trường"})
        assert voice.status_code == 200, voice.text
        assert voice.json()["kind"] == "ENV_STATUS"
        print("REAL_RECOMMENDER READY; future schedules persisted; group=2; simulated peer SUCCEEDED=2")
    finally:
        if peer:
            peer.close()
        host.stop()
