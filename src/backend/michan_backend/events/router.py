"""Frontend WebSocket authentication, subscription and resynchronization boundary."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, FastAPI, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from michan_backend.common.errors import Problem
from michan_backend.identity.repository import valid_session
from michan_backend.identity.security import token_digest

from .hub import TYPES

router = APIRouter()


def authorize(api: FastAPI, digest: str) -> tuple[str, str]:
    """Resolve current session ownership and role for a frontend WebSocket operation."""
    with api.state.sessions() as session:
        _, user = valid_session(session, digest, api.state.clock.utcnow())
        if user.role not in {"ADMIN", "HOME_USER"}:
            raise Problem("FORBIDDEN")

        return user.user_id, user.role


def decode(text: str) -> dict[str, Any]:
    """Parse a bounded JSON object frame without accepting scalar/array envelopes."""
    if len(text.encode("utf-8")) > 16384:
        raise ValueError("FRAME_SIZE")

    value = json.loads(text)
    if not isinstance(value, dict):
        raise TypeError("FRAME_SHAPE")

    return value


@router.websocket("/api/v1/events")
async def events(socket: WebSocket) -> None:
    """Authenticate, authorize and stream bounded frontend invalidations."""
    api = socket.app
    hub = api.state.events
    if (
        socket.query_params
        or socket.headers.get("origin") not in api.state.settings.cors_origins
    ):
        await socket.close(code=1008)
        return

    if hub.pending_auth + len(hub.subscribers) >= 32:
        await socket.close(code=1013)
        return

    hub.pending_auth += 1
    subscriber = None
    receiver = pending = None
    digest = None
    try:
        ip = socket.client.host if socket.client else "unknown"
        api.state.abuse_control.admit(ip, "frontendEvents")
        await socket.accept()
        hello = decode(await asyncio.wait_for(socket.receive_text(), 5))
        if (
            set(hello) != {"type", "access_token"}
            or hello["type"] != "authenticate"
            or not isinstance(hello["access_token"], str)
        ):
            raise ValueError("AUTH_FRAME")

        digest = token_digest(hello["access_token"])
        hello.clear()
        user_id, _ = await run_in_threadpool(authorize, api, digest)
        api.state.abuse_control.admit(ip, "frontendEvents", user_id=user_id)
        subscriber = hub.subscribe(user_id, TYPES)
        subscriber.digest = digest
        hub.pending_auth -= 1
        await socket.send_json(
            {"type": "ready", "resync_required": True, "event_types": sorted(TYPES)}
        )
        receiver = asyncio.create_task(socket.receive_text())
        pending = asyncio.create_task(subscriber.queue.get())
        loop = asyncio.get_running_loop()
        next_auth = loop.time() + 5
        next_ping = loop.time() + 20
        pong_deadline = None
        while True:
            if subscriber.closed:
                await socket.close(code=1008, reason="SESSION_INVALID")
                return

            if subscriber.overflow:
                await socket.close(code=1013, reason="RESYNC_REQUIRED")
                return

            now = loop.time()
            if now >= next_auth:
                await run_in_threadpool(authorize, api, digest)
                next_auth = now + 5

            if pong_deadline is not None and now >= pong_deadline:
                await socket.close(code=1008, reason="HEARTBEAT_TIMEOUT")
                return

            if now >= next_ping:
                await asyncio.wait_for(socket.send_json({"type": "ping"}), 5)
                next_ping, pong_deadline = now + 20, now + 10

            done, _ = await asyncio.wait(
                {receiver, pending},
                timeout=0.25,
                return_when=asyncio.FIRST_COMPLETED
            )
            if receiver in done:
                value = decode(receiver.result())
                api.state.abuse_control.admit(ip, "frontendEvents", user_id=user_id)
                if value == {"type": "pong"}:
                    pong_deadline = None
                elif (
                    set(value) == {"type", "event_types"}
                    and value["type"] == "subscribe"
                ):
                    types = value["event_types"]
                    if (
                        not isinstance(types, list)
                        or len(types) > len(TYPES)
                        or any(not isinstance(t, str) or t not in TYPES for t in types)
                    ):
                        raise ValueError("SUBSCRIPTION")

                    await run_in_threadpool(authorize, api, digest)
                    subscriber.types = set(types)
                    await socket.send_json(
                        {"type": "subscribed", "resync_required": True}
                    )
                else:
                    raise ValueError("FRAME")

                receiver = asyncio.create_task(socket.receive_text())

            if pending in done:
                envelope, owner = pending.result()
                current_user, role = await run_in_threadpool(authorize, api, digest)
                if envelope["type"] in subscriber.types and (
                    envelope["type"] != "command.updated"
                    or role == "ADMIN"
                    or owner == current_user
                ):
                    await asyncio.wait_for(socket.send_json(envelope), 5)

                pending = asyncio.create_task(subscriber.queue.get())
    except (
        Problem,
        ValueError,
        TypeError,
        UnicodeError,
        TimeoutError,
        WebSocketDisconnect,
    ):
        try:
            await socket.close(code=1008, reason="SESSION_OR_PROTOCOL_INVALID")
        except RuntimeError, WebSocketDisconnect:
            pass
    except Exception:  # noqa: BLE001 - Fail closed without leaking SQL/session details.
        # SQL failures fail closed and never disclose tokens or exception text.
        try:
            await socket.close(code=1011, reason="SERVICE_UNAVAILABLE")
        except RuntimeError, WebSocketDisconnect:
            pass
    finally:
        if subscriber is None:
            hub.pending_auth -= 1
        else:
            hub.remove(subscriber)

        for task in (receiver, pending):
            if task is not None:
                task.cancel()

        await asyncio.gather(
            *(t for t in (receiver, pending) if t is not None), return_exceptions=True
        )
