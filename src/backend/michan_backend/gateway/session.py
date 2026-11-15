"""Capability authority shared by transport and service transactions."""
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from secrets import token_hex
from threading import Lock, RLock, local
from uuid import uuid4

from michan_backend.common.clock import Clock
from michan_backend.dashboard.ports import ConnectionSnapshot, ConnectionStatus
from michan_backend.system_settings.gateway_port import (
    GatewayConnectionContext,
    InvalidGatewayConnection,
)


class GatewayState:
    """Thread-safe connection capability, liveness and observation authority."""
    def __init__(self, gateway_id: str, clock: Clock) -> None:
        """Create a new process epoch with closed authority and no trusted observation."""
        self.gateway_id, self.clock = gateway_id, clock
        self.epoch = uuid4().hex
        self.generation = 0
        self.authority = RLock()
        self.mutex = Lock()
        self.local = local()
        self.context = None
        self.lifecycle = "CLOSED"
        self.status, self.observed_at = "UNKNOWN", None
        self.deadline = 0
        self.seq = 0
        self.high_water = None
        self.pending = None
        self.challenges = {}
        self.next_heartbeat = 0
        self.telemetry_admissions = deque()
        self.control_admissions = deque()

    def admit_rate(self, kind: str) -> bool:
        """Charge the bounded telemetry or control rolling window under the short mutex."""
        with self.mutex:
            window, limit = (
                (self.telemetry_admissions, 10)
                if kind == "telemetry" else
                (self.control_admissions, 20)
            )
            now = self.now()
            while window and window[0] <= now - 1:
                window.popleft()

            if len(window) >= limit:
                return False

            window.append(now)

            return True

    def now(self) -> float:
        """Read monotonic seconds for transport budgets and heartbeat deadlines."""
        return self.clock.monotonic_ns() / 1_000_000_000

    def _observation(self, status: ConnectionStatus) -> None:
        """Advance trusted liveness evidence and its pending persistence watermark."""
        self.status, self.observed_at = status, self.clock.utcnow()
        self.seq += 1
        self.high_water = (
            max(self.high_water, self.observed_at)
            if self.high_water else
            self.observed_at
        )
        self.pending = (self.seq, self.high_water)

    def _online(self, context: GatewayConnectionContext | None) -> bool:
        """Check connection identity, lifecycle and deadline while the caller holds the mutex."""
        return (
            self.context is context
            and self.lifecycle == "ONLINE"
            and self.now() < self.deadline
        )

    def is_online(self, context: GatewayConnectionContext | None) -> bool:
        """Check whether a capability still identifies the live current connection."""
        with self.mutex:
            return self._online(context)

    @contextmanager
    def current_connection(self, context: GatewayConnectionContext) -> Iterator[None]:
        # Only worker threads enter this gate. The loop only uses the short mutex.
        """Hold replacement authority for an admitted or preparing callback."""
        with self.authority:
            with self.mutex:
                admitted = getattr(self.local, "admitted", None) is context
                preparing = (getattr(self.local, "ready", None) is context
                    and self.context is context and self.lifecycle == "PREPARING")
                if context is None or not (admitted or preparing or self._online(context)):
                    raise InvalidGatewayConnection()

            yield

    @contextmanager
    def business(self, context: GatewayConnectionContext) -> Iterator[None]:
        """Admit live-connection business work and retain authority until scope exit."""
        with self.authority:
            with self.mutex:
                if not self._online(context):
                    raise InvalidGatewayConnection()

            previous = getattr(self.local, "admitted", None)
            self.local.admitted = context
            try:
                yield
            finally:
                self.local.admitted = previous

    def replace[T](
        self,
        ready: Callable[[GatewayConnectionContext], T],
        *,
        alive: Callable[[], bool] = lambda: True
    ) -> tuple[GatewayConnectionContext, T]:
        """Prepare and install a new connection capability atomically."""
        with self.authority:
            if not alive():
                raise InvalidGatewayConnection()

            with self.mutex:
                self.generation += 1
                context = GatewayConnectionContext(
                    self.gateway_id,
                    f"{self.epoch}:{self.generation}"
                )
                self.context, self.lifecycle = context, "PREPARING"
                self.status, self.observed_at = "UNKNOWN", None

            self.local.ready = context
            try:
                result = ready(context)
                with self.mutex:
                    if (
                        self.context is not context
                        or self.lifecycle != "PREPARING"
                        or not alive()
                    ):
                        raise InvalidGatewayConnection()

                    self.lifecycle = "ONLINE"
                    self.deadline = self.now() + 60
                    self.next_heartbeat = self.now() + 20
                    self.challenges.clear()
                    self._observation("ONLINE")

                return context, result
            except BaseException:
                self.revoke(context)
                raise
            finally:
                self.local.ready = None

    def revoke(self, context: GatewayConnectionContext) -> None:
        """Close the matching capability and publish an offline observation."""
        with self.mutex:
            if self.context is context and self.lifecycle in {"ONLINE", "PREPARING"}:
                self.lifecycle = "CLOSED"
                self._observation("OFFLINE")

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        """Expire stale liveness and return current evidence for the configured Gateway."""
        with self.mutex:
            if gateway_id != self.gateway_id:
                return "UNKNOWN", None

            self._expire()

            return self.status, self.observed_at

    def _expire(self) -> None:
        """Mark a missed heartbeat deadline offline while holding the state mutex."""
        if self.lifecycle == "ONLINE" and self.now() >= self.deadline:
            self.lifecycle = "EXPIRED"
            self._observation("OFFLINE")

    def observe(self, context: GatewayConnectionContext | None) -> bool:
        """Record trusted activity only for the still-live current connection."""
        with self.mutex:
            self._expire()
            if not self._online(context):
                return False

            self._observation("ONLINE")

            return True

    def heartbeat_due(self, context: GatewayConnectionContext) -> str | None:
        """Issue a bounded, expiring challenge when the heartbeat interval elapses."""
        with self.mutex:
            self._expire()
            now = self.now()
            self.challenges = {
                key: expiry
                for key, expiry in self.challenges.items()
                if now < expiry
            }
            if not self._online(context) or now < self.next_heartbeat:
                return None

            self.next_heartbeat = now + 20
            code = token_hex(16)
            if len(self.challenges) < 3:
                self.challenges[code] = min(now + 60, self.deadline)
                return code

            return None

    def heartbeat(self, context: GatewayConnectionContext, code: object) -> bool:
        """Consume one valid challenge and extend the current connection's deadline."""
        with self.mutex:
            self._expire()
            now = self.now()
            if (
                not self._online(context)
                or not isinstance(code, str)
                or now >= self.challenges.get(code, 0)
            ):
                return False

            del self.challenges[code]
            self.deadline = now + 60
            self._observation("ONLINE")

            return True

    def observation_high_water(self, gateway_id: str) -> datetime | None:
        """Return the greatest trusted observation timestamp for this Gateway."""
        with self.mutex:
            return self.high_water if gateway_id == self.gateway_id else None

    def flushed(self, seq: int) -> None:
        """Clear pending persistence only through the successfully flushed sequence."""
        with self.mutex:
            if self.pending is not None and self.pending[0] <= seq:
                self.pending = None
