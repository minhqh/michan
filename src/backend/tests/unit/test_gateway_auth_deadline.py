import asyncio
from types import SimpleNamespace
from typing import ClassVar

import pytest
from starlette.datastructures import Headers

from michan_backend.gateway.router import Connection, gateway


@pytest.mark.parametrize("elapsed,status", [(4.999, 101), (5.0, 408), (5.001, 408)])
def test_auth_completion_at_deadline_is_not_promoted(monkeypatch, elapsed, status):
    now = 0
    calls = []
    async def read_job(kind, operation):
        nonlocal now
        calls.append(kind)
        now = elapsed
    async def run(connection):
        calls.append("ready")
    monkeypatch.setattr(Connection, "run", run)
    adapter = SimpleNamespace(state=SimpleNamespace(now=lambda: now), stopping=False, retiring=None,
        settings=SimpleNamespace(cors_origins=[]), valid_key=lambda value: True,
        scheduler=SimpleNamespace(read_job=read_job), authenticate=lambda: None)
    class Socket:
        scope: ClassVar = {"extensions": {"websocket.http.response": {}}, "subprotocols": ["michan.gateway.v1"]}
        client = SimpleNamespace(host="127.0.0.1")
        headers = Headers({"authorization": "Bearer test"})
        app = SimpleNamespace(state=SimpleNamespace(gateway=adapter))
        async def accept(self, **kwargs):
            calls.append(101)
        async def send_denial_response(self, response):
            calls.append(response.status_code)
    asyncio.run(gateway(Socket()))
    assert status in calls
    assert ("ready" in calls) == (status == 101)
