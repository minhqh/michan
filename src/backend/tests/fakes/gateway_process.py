"""Real transport test host; private stdin/stdout IPC, never product endpoints."""
import asyncio
import json
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import uvicorn

from michan_backend.common.config import Settings
from michan_backend.main import create_app


def peak_resident_bytes():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in ("peak", "working", "peak_paged", "paged",
                    "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
            raise OSError("Process memory measurement failed")
        return counters.peak
    import resource
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


class TransportClock:
    def __init__(self):
        self.wall_offset = 0.0
        self.mono_offset = 0.0
        self.fixed_wall = None
        self.fixed_mono = None

    def utcnow(self):
        return (self.fixed_wall or datetime.now(UTC)) + timedelta(seconds=self.wall_offset)

    def monotonic_ns(self):
        return (self.fixed_mono if self.fixed_mono is not None else time.monotonic_ns()) + int(self.mono_offset * 1_000_000_000)


def main():
    clock = TransportClock()
    app = create_app(Settings(_env_file=None), clock=clock)
    faults = {}
    command_permits = []
    if hasattr(app.state.commands, "start_dispatch"):
        original_dispatch = app.state.commands.start_dispatch
        def start_dispatch(*args, **kwargs):
            fault = faults.get("command_dispatch")
            if fault:
                fault["entered"].set()
                if not fault["release"].wait(30):
                    raise RuntimeError("Test dispatch barrier timed out")
            result = original_dispatch(*args, **kwargs)
            fault = faults.get("command_after_marker")
            if fault and result is not None:
                fault["entered"].set()
                if not fault["release"].wait(30):
                    raise RuntimeError("Test marker barrier timed out")
            return result
        app.state.commands.start_dispatch = start_dispatch
    denial_counts = {}
    from michan_backend.gateway import router as gateway_router
    original_deny = gateway_router.deny
    async def deny(socket, status, code):
        denial_counts[code] = denial_counts.get(code, 0) + 1
        await original_deny(socket, status, code)
    gateway_router.deny = deny
    send_metrics = {"active": 0, "max_active": 0, "starts": [], "cancelled": 0}
    from starlette.websockets import WebSocket
    original_send = WebSocket.send_text
    async def send_text(socket, data):
        kind = json.loads(data).get("type")
        send_metrics["active"] += 1
        send_metrics["max_active"] = max(send_metrics["max_active"], send_metrics["active"])
        send_metrics["starts"].append({"type": kind, "at": time.monotonic()})
        send_metrics["starts"] = send_metrics["starts"][-100:]
        try:
            fault = faults.get("send")
            if fault and kind == "settings.snapshot":
                fault["entered"].set()
                while not fault["release"].is_set():
                    await asyncio.sleep(0.01)
            await original_send(socket, data)
            fault = faults.get("send_after")
            if fault and kind == fault["code"]:
                fault["entered"].set()
                while not fault["release"].is_set():
                    await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            send_metrics["cancelled"] += 1
            raise
        finally:
            send_metrics["active"] -= 1
    WebSocket.send_text = send_text
    from michan_backend.dashboard import ingestion
    original_ingest = ingestion.ingest
    def ingest(*args, **kwargs):
        fault = faults.get("transaction")
        if fault:
            fault["entered"].set()
            if not fault["release"].wait(30):
                raise RuntimeError("Test transaction barrier timed out")
        return original_ingest(*args, **kwargs)
    ingestion.ingest = ingest
    from sqlalchemy import event as sql_event
    engine = app.state.dashboard.sessions.kw["bind"]
    def after_sql(conn, cursor, sql, parameters, context, many):
        fault = faults.get("sql")
        if fault and sql.startswith(("INSERT INTO " + fault["code"], "UPDATE " + fault["code"])):
            fault["entered"].set()
            if fault["mode"] == "block":
                if not fault["release"].wait(30):
                    raise RuntimeError("Test SQL barrier timed out")
            else:
                raise RuntimeError("Injected SQL stage failure")
    def before_commit(conn):
        fault = faults.get("sql")
        if fault and fault["code"] == "commit":
            fault["entered"].set()
            raise RuntimeError("Injected commit failure")
    sql_event.listen(engine, "after_cursor_execute", after_sql)
    sql_event.listen(engine, "commit", before_commit)
    original_notify = app.state.gateway.notify_settings_available
    def notify(gateway_id):
        if "notify" not in faults:
            original_notify(gateway_id)
    app.state.gateway.notify_settings_available = notify
    for name in ("authenticate", "replace", "ingest", "receipt", "latest_settings"):
        original = getattr(app.state.gateway, name)
        def wrapped(*args, _name=name, _original=original, **kwargs):
            fault = faults.get(_name)
            if fault:
                if _name == "replace":
                    fault["alive"] = kwargs.get("alive")
                fault["entered"].set()
                if fault["mode"] == "block":
                    if not fault["release"].wait(30):
                        raise RuntimeError("Test barrier timed out")
                elif fault["mode"] == "error":
                    from michan_backend.common.errors import Problem
                    raise Problem(fault["code"])
            return _original(*args, **kwargs)
        setattr(app.state.gateway, name, wrapped)
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=int(sys.argv[1]), workers=1,
        ws="websockets", ws_max_size=16384, ws_max_queue=16,
        ws_per_message_deflate=False, ws_ping_interval=None, ws_ping_timeout=None,
        access_log=False, proxy_headers=False, log_level="warning",
    ))

    def commands():
        for line in sys.stdin:
            command = json.loads(line)
            action = command["action"]
            result = {"ok": True}
            if action == "advance":
                clock.mono_offset += command.get("monotonic", 0)
                clock.wall_offset += command.get("wall", 0)
            elif action == "freeze":
                clock.fixed_wall = datetime.fromisoformat(command["utc"])
                clock.fixed_mono = time.monotonic_ns()
            elif action == "snapshot":
                result["connection"] = app.state.dashboard.connections.snapshot("test-gateway")
            elif action == "recommendation":
                from michan_backend.recommender.contract import RecommendResponse
                app.state.recommender.accept(RecommendResponse.model_validate(command["payload"]))
            elif action == "command_capacity":
                if command["mode"] == "fill":
                    while app.state.commands.capacity.acquire(blocking=False):
                        command_permits.append(True)
                else:
                    while command_permits:
                        command_permits.pop()
                        app.state.commands.capacity.release()
                result["held"] = len(command_permits)
            elif action == "fault":
                name = command["target"]
                assert name in {"authenticate", "replace", "ingest", "receipt", "send", "transaction", "sql", "latest_settings", "notify", "command_dispatch", "command_after_marker", "send_after"}
                if name in faults:
                    faults[name]["release"].set()
                if command["mode"] == "clear":
                    faults.pop(name, None)
                else:
                    faults[name] = {"mode": command["mode"], "code": command.get("code", "STORAGE_UNAVAILABLE"),
                                        "entered": threading.Event(), "release": threading.Event()}
            elif action == "barrier":
                result["entered"] = faults[command["target"]]["entered"].is_set()
                alive = faults[command["target"]].get("alive")
                if alive is not None:
                    result["alive"] = alive()
            elif action == "metrics":
                result["send"] = send_metrics
                result["credits"] = app.state.gateway.scheduler.mailbox.credits
                result["high_water"] = app.state.gateway.scheduler.mailbox.high_water
                result["ready_pending"] = app.state.gateway.scheduler.ready_job is not None
                result["denials"] = dict(denial_counts)
                result["peak_resident_bytes"] = peak_resident_bytes()
            elif action == "close":
                connection = app.state.gateway.connection
                if connection is None:
                    result["ok"] = False
                else:
                    app.state.gateway.loop.call_soon_threadsafe(
                        lambda connection=connection, code=command["code"], reason=command["reason"]:
                            connection.request_close(code, reason, error=True))
            elif action == "stop":
                server.should_exit = True
            else:
                result = {"ok": False, "error": "UNKNOWN_TEST_COMMAND"}
            print(json.dumps(result, default=str), flush=True)
    threading.Thread(target=commands, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
