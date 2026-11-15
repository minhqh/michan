"""Settings persistence and DRAFT-MOCK Gateway callbacks."""
import logging
from contextlib import AbstractContextManager
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.changes import changed
from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import without_mutation, write_transaction
from michan_backend.common.errors import Problem
from michan_backend.identity.repository import valid_session
from michan_backend.identity.security import token_digest

from . import repository
from .gateway_port import (
    GatewayAdapterPort,
    GatewayConnectionContext,
    GatewayReceipt,
    GatewaySnapshot,
    InvalidGatewayConnection,
    ReceiptResult,
)
from .schemas import SettingsPatch


class SettingsService:
    """Own versioned settings updates and connection-authorized Gateway receipts."""
    def __init__(
        self,
        sessions: sessionmaker[Session],
        clock: Clock,
        config: Settings,
        gateway_port: GatewayAdapterPort | None = None
    ) -> None:
        """Bind persistence, time, configuration and an optional Gateway authority port."""
        self.sessions, self.clock, self.config = sessions, clock, config
        self.gateway_port = gateway_port

    def read(self, token: str) -> dict[str, Any]:
        """Authenticate the current session and read the validated public settings."""
        with self.sessions() as session:
            _auth, user = valid_session(
                session,
                token_digest(token),
                self.clock.utcnow()
            )
            if user.role not in {"HOME_USER", "ADMIN"}:
                raise Problem("FORBIDDEN")

            return repository.public_settings(
                repository.read_snapshot(session, self.config.gateway_id)
            )

    def patch(self, token: str, changes: SettingsPatch) -> dict[str, Any]:
        """Apply an Admin patch atomically and notify the Gateway after commit."""
        def apply(session: Session) -> tuple[dict[str, Any], bool]:
            """Revalidate Admin/version, update settings and collect transactional changes."""
            _auth, actor = valid_session(session, token_digest(token), self.clock.utcnow())
            if actor.role != "ADMIN":
                raise Problem("FORBIDDEN")

            row = repository.read_snapshot(session, self.config.gateway_id)
            if row["settings_version"] != changes.expected_version:
                raise Problem("SETTINGS_VERSION_CONFLICT")

            values = changes.storage_values()
            if all(row[name] == value for name, value in values.items()):
                return without_mutation((repository.public_settings(row), False))

            previous_desired = row["desired_gateway_version"]
            updated = repository.conditional_update(
                session,
                row,
                values,
                actor.user_id,
                self.clock.utcnow()
            )
            projection_changed = updated["desired_gateway_version"] != previous_desired
            changed(
                session,
                "settings.updated",
                self.config.gateway_id,
                version=updated["settings_version"]
            )
            if hasattr(self, "on_change"):
                self.on_change(session, updated)

            return repository.public_settings(updated), projection_changed

        result, projection_changed = write_transaction(
            self.sessions,
            apply,
            max_attempts=self.config.db_tx_max_attempts
        )
        if projection_changed and self.gateway_port is not None:
            try:
                self.gateway_port.notify_settings_available(self.config.gateway_id)
            except Exception:  # noqa: BLE001 - A failed adapter hint must not invalidate the committed settings.
                # The durable desired version drives recovery after a lost hint.
                logging.getLogger("michan_backend").warning(
                    "Gateway settings notification unavailable"
                )

        return result

    def read_latest_gateway_snapshot(self, gateway_id: str) -> GatewaySnapshot:
        """Read the desired settings projection for the configured Gateway only."""
        if gateway_id != self.config.gateway_id:
            raise InvalidGatewayConnection()

        with self.sessions() as session:
            return repository.gateway_snapshot(repository.read_snapshot(session, gateway_id))

    def _connection_gate(
        self,
        context: GatewayConnectionContext
    ) -> AbstractContextManager[None]:
        """Require the adapter's current connection capability for a Gateway callback."""
        if (self.gateway_port is None or not isinstance(context, GatewayConnectionContext)
            or context.gateway_id != self.config.gateway_id):
            raise InvalidGatewayConnection()

        return self.gateway_port.current_connection(context)

    def gateway_connection_ready(
        self,
        context: GatewayConnectionContext
    ) -> GatewaySnapshot:
        """Clear old receipt state and return settings while replacement is locked."""
        def ready(session: Session) -> GatewaySnapshot:
            """Reset connection-specific acknowledgement or roll back an unchanged snapshot."""
            row = repository.read_snapshot(session, self.config.gateway_id)
            snapshot = repository.gateway_snapshot(row)
            if row["acknowledged_gateway_version"] is None:
                return without_mutation(snapshot)

            changed(session, "settings.updated", self.config.gateway_id)
            repository.clear_receipt(session)

            return snapshot

        # Adapter holds its current-connection lock through the DB commit.
        with self._connection_gate(context):
            return write_transaction(
                self.sessions,
                ready,
                max_attempts=self.config.db_tx_max_attempts
            )

    def record_gateway_receipt(
        self,
        context: GatewayConnectionContext,
        payload: dict[str, Any]
    ) -> ReceiptResult:
        """Validate a receipt and classify it as accepted, duplicate, stale or invalid."""
        try:
            receipt = GatewayReceipt.model_validate(payload)
        except ValidationError:
            return "invalid"

        if receipt.gateway_id != self.config.gateway_id:
            return "invalid"

        def acknowledge(session: Session) -> ReceiptResult:
            """Record only the current desired version under the mutation guard."""
            row = repository.read_snapshot(session, self.config.gateway_id)
            desired = row["desired_gateway_version"]
            if receipt.config_version < desired:
                return without_mutation("stale")

            if receipt.config_version > desired:
                return without_mutation("invalid")

            if row["acknowledged_gateway_version"] == desired:
                return without_mutation("duplicate")

            changed(session, "settings.updated", self.config.gateway_id)
            repository.record_receipt(session, desired, self.clock.utcnow())

            return "accepted"

        try:
            with self._connection_gate(context):
                return write_transaction(
                    self.sessions,
                    acknowledge,
                    max_attempts=self.config.db_tx_max_attempts
                )
        except InvalidGatewayConnection:
            return "invalid"
