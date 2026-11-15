"""Loopback subprocess harness using the real HTTP and WebSocket entry points."""
import json
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from websockets.sync.client import connect

from tests.auth_support import PASSWORD

BACKEND = Path(__file__).resolve().parents[1]
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def wait_ready_observation_persisted(host, engine):
    """Fence the independent ready-observation write before a rollback snapshot.

    An empty scheduler queue is insufficient: the timer may not have queued its
    first flush yet. Read the exact trusted observation through private test IPC
    and wait for that timestamp to be committed on the real test database.
    """
    from sqlalchemy import select

    from michan_backend.dashboard.models import GatewayLastSeen

    status, observed_at = host.command("snapshot")["connection"]
    assert status == "ONLINE" and observed_at is not None
    expected = datetime.fromisoformat(observed_at)
    deadline = time.monotonic() + 5
    while True:
        with engine.connect() as connection:
            seen = connection.scalar(select(GatewayLastSeen.last_seen))
        if seen is not None and seen >= expected:
            return
        assert time.monotonic() < deadline, "Ready observation was not persisted"
        time.sleep(0.01)


class GatewayHost:
    def __init__(self, settings, engine, directory):
        self.credential = secrets.token_urlsafe(32)
        self.env = {
            **os.environ, "DATABASE_URL": settings.database_url.get_secret_value(),
            "GATEWAY_ID": settings.gateway_id, "GATEWAY_CREDENTIAL": self.credential,
            "CORS_ORIGINS": json.dumps(settings.cors_origins),
            "WEB_CONCURRENCY": "1", "UVICORN_WORKERS": "1", "FORWARDED_ALLOW_IPS": "",
        }
        if engine.dialect.name == "postgresql":
            with engine.connect() as connection:
                schema = connection.scalar(text("SELECT current_schema()"))
            assert re.fullmatch("michan_test_[0-9a-f]{32}", schema)
            self.env["PGOPTIONS"] = f"-c search_path={schema}"
        self.log_path = directory / "gateway-host.log"
        self.process = None

    def start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.http_url = f"http://127.0.0.1:{self.port}"
        self.ws_url = f"ws://127.0.0.1:{self.port}/ws/v1/gateway"
        self.log = self.log_path.open("a", encoding="utf-8")
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-m", "tests.fakes.gateway_process", str(self.port)],
            cwd=BACKEND, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.log, text=True, encoding="utf-8", creationflags=HIDDEN,
        )
        self.replies = queue.Queue()
        def read():
            for line in self.process.stdout:
                self.replies.put(json.loads(line))
        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        self.http = httpx.Client(base_url=self.http_url, timeout=10, trust_env=False)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            assert self.process.poll() is None, "Transport host exited; inspect sanitized test log"
            try:
                if self.http.get("/api/v1/auth/me").status_code == 401:
                    return self
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        raise AssertionError("Transport host startup deadline")

    def command(self, action, **values):
        self.process.stdin.write(json.dumps(dict(action=action, **values)) + "\n")
        self.process.stdin.flush()
        return self.replies.get(timeout=10)

    def login(self, username="Minh"):
        response = self.http.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def connect(self, **options):
        defaults = {"additional_headers": {"Authorization": "Bearer " + self.credential},
                        "subprotocols": ["michan.gateway.v1"], "compression": None,
                        "ping_interval": None, "open_timeout": 10, "close_timeout": 2, "proxy": None}
        defaults.update(options)
        return connect(self.ws_url, **defaults)

    def stop(self):
        if self.process is None:
            return
        try:
            if self.process.poll() is None:
                self.command("stop")
                try:
                    self.process.wait(20)
                except subprocess.TimeoutExpired as error:
                    raise AssertionError("Transport shutdown did not drain") from error
        finally:
            # Reap only this fixture's Popen child even if startup or IPC failed.
            # Preserve the failure above instead of treating forced cleanup as PASS.
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(10)
            self.http.close()
            self.process.stdin.close()
            self.reader.join(5)
            self.process.stdout.close()
            self.log.close()
            self.process = None


@pytest.fixture
def gateway_host(dashboard, database_settings, db_engine, tmp_path):
    host = GatewayHost(database_settings, db_engine, tmp_path)
    try:
        yield host.start()
    finally:
        host.stop()
