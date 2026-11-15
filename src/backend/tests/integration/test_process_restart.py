"""Exercise the quickstart against two separate Uvicorn processes on one test database."""
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from tests.auth_support import bearer

BACKEND = Path(__file__).resolve().parents[2]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
pytestmark = pytest.mark.database


def cli(env, *arguments):
    subprocess.run([sys.executable, "-m", *arguments], cwd=BACKEND, env=env,
                   check=True, timeout=60, creationflags=HIDDEN)


@contextmanager
def server(env, log):
    # Let the OS allocate the loopback port atomically, including for concurrent test runs.
    with log.open("wb") as output:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "michan_backend.main:create_app",
                                 "--factory", "--host", "127.0.0.1", "--port", "0", "--workers", "1",
                                 "--no-proxy-headers", "--no-access-log"],
                                cwd=BACKEND, env=env, stdout=output, stderr=output, creationflags=HIDDEN)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Uvicorn exited during startup ({proc.returncode})")
                match = re.search(rb"Uvicorn running on (http://127\.0\.0\.1:\d+)", log.read_bytes())
                if match:
                    with httpx.Client(base_url=match[1].decode(), trust_env=False, timeout=10) as client:
                        yield client
                    return
                time.sleep(0.05)
            raise TimeoutError("Uvicorn startup timed out")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=15)


def test_quickstart_and_restart_preserve_sessions_and_revocation(database_settings, tmp_path, request):
    env = {**os.environ, "DATABASE_URL": database_settings.database_url.get_secret_value(),
           "GATEWAY_ID": database_settings.gateway_id,
           "CORS_ORIGINS": json.dumps(database_settings.cors_origins), "FORWARDED_ALLOW_IPS": "",
           "WEB_CONCURRENCY": "1", "UVICORN_WORKERS": "1", "SESSION_TTL_SECONDS": "3600"}
    if os.environ.get("TEST_DATABASE_KIND") == "postgresql":
        # Reuse the same isolated per-test schema created by the PostgreSQL fixture.
        engine = request.getfixturevalue("db_engine")
        with engine.connect() as conn:
            schema = conn.scalar(text("SELECT current_schema()"))
        assert re.fullmatch("michan_test_[0-9a-f]{32}", schema)
        env["PGOPTIONS"] = f"-c search_path={schema}"
    password = secrets.token_urlsafe(24)
    creds = {"username": "smoke-admin", "password": password}
    cli(env, "alembic", "upgrade", "head")
    cli({**env, "BOOTSTRAP_ADMIN_USERNAME": creds["username"], "BOOTSTRAP_ADMIN_PASSWORD": password},
        "michan_backend.cli", "bootstrap-admin")
    def sign_in(client, username):
        r = client.post("/api/v1/auth/login", json={**creds, "username": username})
        r.raise_for_status()
        return bearer(r.json()["access_token"])

    with server(env, tmp_path / "first.log") as client:
        active = sign_in(client, creds["username"])
        revoked = sign_in(client, creds["username"])
        initial = client.get("/api/v1/auth/me", headers=active).raise_for_status().json()
        assert initial["role"] == "ADMIN"
        assert client.post("/api/v1/auth/logout", headers=revoked).status_code == 204
        # Both successful logins and validation failures consume the login budget.
        for _ in range(8):
            assert client.post("/api/v1/auth/login", json={}).status_code == 422
        blocked = client.post("/api/v1/auth/login", json={})
        assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0

    with server(env, tmp_path / "second.log") as client:
        assert client.get("/api/v1/auth/me", headers=active).raise_for_status().json() == initial
        response = client.get("/api/v1/auth/me", headers=revoked)
        assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"
        fresh = sign_in(client, creds["username"])
        assert client.get("/api/v1/auth/me", headers=fresh).raise_for_status().json() == initial
    for log in (tmp_path / "first.log", tmp_path / "second.log"):
        output = log.read_text()
        assert password not in output
        assert all(h["Authorization"] not in output for h in (active, revoked, fresh))
