"""No replay log: subscribers resynchronize authoritative HTTP snapshots."""

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from michan_backend.common.clock import Clock

TYPES = frozenset(
    {
        "sensor.updated",
        "gateway.connection_changed",
        "device.updated",
        "command.updated",
        "settings.updated",
        "suggestion.updated",
        "alert.updated",
    }
)


@dataclass(eq=False)
class Subscriber:
    """One bounded frontend subscription with session revocation and overflow flags."""
    user_id: str
    types: set[str]
    queue: asyncio.Queue[tuple[dict[str, Any], str | None]] = field(default_factory=lambda: asyncio.Queue(64))
    overflow: bool = False
    closed: bool = False
    digest: str | None = None


class EventHub:
    """Loop-owned invalidation fan-out; clients recover authoritative state over HTTP."""
    def __init__(self, clock: Clock) -> None:
        """Create an empty subscription set and a fresh process event epoch."""
        self.clock = clock
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subscribers: set[Subscriber] = set()
        self.pending_auth = 0
        self.epoch = str(uuid4())
        self.sequence = 0

    def start(self) -> None:
        """Bind publication to the currently running application event loop."""
        self.loop = asyncio.get_running_loop()

    def subscribe(self, user_id: str, types: Iterable[str]) -> Subscriber:
        """Reserve a bounded subscription for a user and its requested resource types."""
        if (
            len(self.subscribers) >= 32
            or sum(s.user_id == user_id for s in self.subscribers) >= 2
        ):
            raise ValueError("CONNECTION_LIMIT")

        subscriber = Subscriber(user_id, set(types))
        self.subscribers.add(subscriber)

        return subscriber

    def revoke(self, digest: str) -> None:
        """Schedule session revocation safely from any worker thread."""
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self._revoke, digest)

    def _revoke(self, digest: str) -> None:
        """Mark matching subscriptions closed on the owning event loop."""
        for subscriber in self.subscribers:
            if subscriber.digest == digest:
                subscriber.closed = True

    def remove(self, subscriber: Subscriber) -> None:
        """Remove a disconnected subscriber without affecting other sessions."""
        self.subscribers.discard(subscriber)

    def publish(self, type: str, resource_id: str, owner: str | None = None, resource_version: int | None = None) -> None:
        """Schedule a best-effort invalidation after commit without doing socket I/O."""
        if self.loop is None or self.loop.is_closed():
            return

        # Runs from SQL workers too. No socket operation in a DB callback.
        try:
            self.loop.call_soon_threadsafe(
                self._publish,
                type,
                resource_id,
                owner,
                resource_version
            )
        except RuntimeError:
            logging.getLogger(__name__).warning("EVENT_DELIVERY_UNAVAILABLE")

    def _publish(self, kind: str, resource_id: str, owner: str | None, version: int | None) -> None:
        """Fan out a sequenced invalidation and flag subscribers whose queues overflow."""
        if kind not in TYPES:
            return

        self.sequence += 1
        envelope = {
            "event_id": f"{self.epoch}:{self.sequence}",
            "type": kind,
            "occurred_at": self.clock.utcnow().isoformat(),
            "resource_id": resource_id,
            "resource_version": version,
            "data": {"refresh": True},
        }
        for subscriber in tuple(self.subscribers):
            if kind not in subscriber.types:
                continue

            try:
                subscriber.queue.put_nowait((envelope, owner))
            except asyncio.QueueFull:
                subscriber.overflow = True

    def close(self) -> None:
        """Mark subscribers for resynchronization and detach the event loop."""
        for subscriber in tuple(self.subscribers):
            subscriber.overflow = True

        self.subscribers.clear()
        self.loop = None
