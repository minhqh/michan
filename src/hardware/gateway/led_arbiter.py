"""LED alert overlay arbiter (SECURITY / DISCONNECT).

The arbiter owns the ``led.alert.state`` snapshot semantics:

* a transition (state or reason set changes) bumps ``source_revision`` once;
* every emitted snapshot bumps ``report_sequence``;
* a fresh ``control.sync`` for ``led-01`` restarts ``report_sequence`` at 1;
* refreshes keep ``source_revision`` unchanged;
* ``observed_at`` is strictly increasing.
"""

try:
    from . import models
except ImportError:  # pragma: no cover
    import models


class LedArbiter:
    def __init__(self, storage, gateway_id, clock_status_provider=None):
        self.storage = storage
        self.gateway_id = gateway_id
        self._clock_status = clock_status_provider or (lambda: "TRUSTED")
        self._security = False
        self._disconnected = False

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    @property
    def reasons(self):
        values = set()
        if self._disconnected:
            values.add("DISCONNECT")
        if self._security:
            values.add("SECURITY")
        return sorted(values)

    @property
    def state(self):
        return "ACTIVE" if self.reasons else "INACTIVE"

    @property
    def security(self):
        return self._security

    @property
    def disconnected(self):
        return self._disconnected

    # ------------------------------------------------------------------
    # Mutators
    # ------------------------------------------------------------------
    def restore(self, security=None, disconnected=None):
        """Restore persisted flags without emitting a transition."""
        if security is not None:
            self._security = bool(security)
        if disconnected is not None:
            self._disconnected = bool(disconnected)

    def set_security(self, value):
        value = bool(value)
        if value == self._security:
            return None
        self._security = value
        return self._transition()

    def set_disconnected(self, value):
        value = bool(value)
        if value == self._disconnected:
            return None
        self._disconnected = value
        return self._transition()

    def _transition(self):
        snapshot = self.storage.advance_led_report(
            self.state, self.reasons, bump_revision=True
        )
        return self.frame(snapshot)

    def bind_sync(self, sync_id):
        """Restart the report sequence for a new ``control.sync`` (seq = 1)."""
        # Pass the in-RAM overlay so a restore() that changed security/disconnect
        # is reflected in the revision decision made by bind_led_sync itself.
        self.storage.bind_led_sync(
            sync_id, state=self.state, reasons=self.reasons
        )
        snapshot = self.storage.advance_led_report(
            self.state, self.reasons, bump_revision=False
        )
        return self.frame(snapshot)

    def refresh(self):
        snapshot = self.storage.advance_led_report(
            self.state, self.reasons, bump_revision=False
        )
        return self.frame(snapshot)

    def current(self):
        """Return the current frame without changing any counter."""
        return self.frame(self.storage.led_snapshot())

    def snapshot(self):
        return self.current()

    # ------------------------------------------------------------------
    # Frame
    # ------------------------------------------------------------------
    def frame(self, snapshot):
        return models.build_frame(
            "led.alert.state",
            self.gateway_id,
            device_id="led-01",
            ledger_id=self.storage.ledger_id,
            sync_id=snapshot["sync_id"],
            report_sequence=int(snapshot["report_sequence"]),
            source_revision=int(snapshot["source_revision"]),
            state=snapshot["state"],
            reasons=list(snapshot["reasons"]),
            observed_at=snapshot["observed_at"],
            clock_status=self._clock_status(),
        )
