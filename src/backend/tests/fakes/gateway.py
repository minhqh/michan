"""DRAFT-MOCK Gateway persistence/current-connection/retry. Used only by tests."""
from contextlib import contextmanager
from threading import RLock

from michan_backend.system_settings.gateway_port import (
    GatewayConnectionContext,
    GatewaySettingsPort,
    GatewaySnapshot,
    InvalidGatewayConnection,
)


class FakeGateway:
    def __init__(self):
        self.persisted: GatewaySnapshot | None = None

    def apply(self, snapshot: GatewaySnapshot):
        snapshot = GatewaySnapshot.model_validate(snapshot.model_dump())
        if self.persisted is not None:
            if snapshot.gateway_id != self.persisted.gateway_id:
                return "invalid"
            if snapshot.config_version < self.persisted.config_version:
                return "stale"
            if snapshot.config_version == self.persisted.config_version:
                return "duplicate" if snapshot == self.persisted else "invalid"
        self.persisted = snapshot
        return "accepted"

    def receipt(self):
        if self.persisted is None:
            raise ValueError("No persisted mock configuration")
        return {"type": "settings.applied", "schema_version": 1,
                    "gateway_id": self.persisted.gateway_id, "config_version": self.persisted.config_version}


class FakeGatewayAdapter:
    # The fake retries after five seconds when driven by the test clock.
    RETRY_NS = 5_000_000_000

    def __init__(self, gateway_id, gateway, clock):
        self.gateway_id, self.gateway, self.clock = gateway_id, gateway, clock
        self.service: GatewaySettingsPort | None = None
        self.current = None
        self.lock = RLock()
        self.sent = []
        self.notifications = []
        self.fail_notify = False
        self.fail_send = False
        self.on_notify = None
        self.last_attempt = clock.monotonic_ns()
        self.confirmed_version = None

    def bind(self, service: GatewaySettingsPort):
        self.service = service

    @contextmanager
    def current_connection(self, context):
        with self.lock:
            if context is not self.current or context is None or context.gateway_id != self.gateway_id:
                raise InvalidGatewayConnection()
            yield

    def connect(self, connection_id):
        with self.lock:
            context = GatewayConnectionContext(self.gateway_id, connection_id)
            self.current = context
            self.confirmed_version = None
            try:
                snapshot = self.service.gateway_connection_ready(context)
            except Exception:
                self.current = None
                raise
            self._send(snapshot)
            return context

    def disconnect(self):
        with self.lock:
            self.current = None

    def _send(self, snapshot):
        self.last_attempt = self.clock.monotonic_ns()
        if self.current is None or self.fail_send:
            return False
        self.sent.append(snapshot)
        self.gateway.apply(snapshot)
        return True

    def send_latest(self):
        with self.lock:
            if self.current is None:
                return False
            snapshot = self.service.read_latest_gateway_snapshot(self.gateway_id)
            return self._send(snapshot)

    def receive(self, context, payload=None):
        payload = self.gateway.receipt() if payload is None else payload
        with self.lock:
            result = self.service.record_gateway_receipt(context, payload)
            if result in {"accepted", "duplicate"}:
                self.confirmed_version = payload["config_version"]
            return result

    def notify_settings_available(self, gateway_id):
        if gateway_id != self.gateway_id:
            raise InvalidGatewayConnection()
        if self.on_notify is not None:
            self.on_notify()
        if self.fail_notify:
            raise RuntimeError("Mock notification failure")
        self.notifications.append(gateway_id)
        # Keep only a hint. Tests explicitly trigger dispatch or retry.

    def retry_tick(self):
        with self.lock:
            if self.current is None or self.clock.monotonic_ns() - self.last_attempt < self.RETRY_NS:
                return False
            latest = self.service.read_latest_gateway_snapshot(self.gateway_id)
            if self.confirmed_version == latest.config_version:
                return False
            return self._send(latest)
