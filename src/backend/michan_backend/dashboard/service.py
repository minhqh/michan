"""Guarded catalog provisioning and authenticated read-only projections."""

import secrets
from hashlib import sha256
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import DataIntegrityError, without_mutation, write_transaction
from michan_backend.common.errors import Problem
from michan_backend.identity.repository import valid_session

from . import repository
from .canonical import canonical
from .connection_memory import InMemoryConnectionObservations
from .ports import ConnectionObservationPort, ConnectionObservationUnavailable
from .provisioning import validate
from .responses import stamp
from .schemas import ItemsResponse

ProvisionResult = Literal["CREATED", "NO_CHANGE", "CATALOG_CONFLICT"]


class DashboardService:
    """Coordinate guarded provisioning and authorized catalog reads."""
    def __init__(
        self,
        sessions: sessionmaker[Session],
        clock: Clock,
        settings: Settings,
        connections: ConnectionObservationPort | None = None,
    ) -> None:
        """Bind persistence/clock/config and an optional trusted connection-observation port."""
        self.sessions, self.clock, self.settings = sessions, clock, settings
        self.connections = (
            connections if connections is not None else InMemoryConnectionObservations()
        )


    def provision(self, value: dict[str, Any]) -> ProvisionResult:
        """Deployer operation, never a dashboard HTTP mutation."""
        try:
            value = validate(value, self.settings.gateway_id)
        except (TypeError, KeyError, UnicodeError, ArithmeticError):
            raise ValueError("Invalid manifest") from None

        content = canonical(value)

        def operation(session: Session) -> ProvisionResult:
            """Create an empty catalog or roll back an identical/conflicting provisioning request."""
            metadata, _, _ = repository.readiness(
                session,
                self.settings.gateway_id,
                allow_empty=True
            )
            if metadata["provisioned_at"] is not None:
                return without_mutation(
                    "NO_CHANGE"
                    if metadata["canonical_manifest"] == content
                    else "CATALOG_CONFLICT"
                )

            repository.create_catalog(
                session,
                value,
                content=content,
                provisioned_at=self.clock.utcnow(),
                catalog_id=str(uuid4()),
                fingerprint=sha256(content.encode()).hexdigest(),
                cursor_key=secrets.token_bytes(32),
            )

            return "CREATED"

        return write_transaction(
            self.sessions,
            operation,
            max_attempts=self.settings.db_tx_max_attempts
        )


    def _authorize(self, session: Session, digest: str) -> str:
        # Admission happened earlier: re-read session AND current role before data access.
        """Revalidate session and current role before opening a dashboard data projection."""
        if not isinstance(digest, str) or not digest:
            raise Problem("SESSION_INVALID")

        _, user = valid_session(session, digest, self.clock.utcnow())
        if user.role not in {"HOME_USER", "ADMIN"}:
            raise Problem("FORBIDDEN")

        return user.user_id


    def gateways(self, *, digest: str, gateway_id: str | None = None) -> ItemsResponse:
        """Authorize a user and return filtered Gateway liveness projections."""
        with self.sessions() as session:
            self._authorize(session, digest)
            return self._gateways(session, gateway_id)


    def trusted_gateways(self, *, gateway_id: str | None = None) -> ItemsResponse:
        """Internal read. HTTP handlers must use gateways with a session digest."""
        with self.sessions() as session:
            return self._gateways(session, gateway_id)


    def _gateways(self, session: Session, gateway_id: str | None) -> ItemsResponse:
        """Combine validated catalog identity with trusted current/persisted observations."""
        _, catalog, _ = repository.readiness(session, self.settings.gateway_id)
        gateway = catalog["gateway"]
        last_seen = repository.read_last_seen(session, gateway["gateway_id"])
        try:
            status, observed_at = self.connections.snapshot(gateway["gateway_id"])
        except ConnectionObservationUnavailable:
            status, observed_at = "UNKNOWN", None

        if status not in {"ONLINE", "OFFLINE", "UNKNOWN"}:
            raise DataIntegrityError()

        result = dict(
            gateway,
            connection={
                "status": status,
                "observed_at": stamp(observed_at),
                "last_seen": stamp(last_seen),
            },
        )

        return {
            "items": [result]
            if gateway_id is None or gateway_id == gateway["gateway_id"]
            else []
        }


    def devices(self, *, digest: str, gateway_id: str | None = None) -> ItemsResponse:
        """Authorize a user and return provisioned device identities."""
        with self.sessions() as session:
            self._authorize(session, digest)
            return self._devices(session, gateway_id)


    def trusted_devices(self, *, gateway_id: str | None = None) -> ItemsResponse:
        """Read devices for an internal adapter without supplying HTTP authorization."""
        with self.sessions() as session:
            return self._devices(session, gateway_id)


    def _devices(self, session: Session, gateway_id: str | None) -> ItemsResponse:
        """Project validated catalog identities without inferring physical state."""
        _, catalog, _ = repository.readiness(session, self.settings.gateway_id)
        return {
            "items": [
                dict(device, confirmed_state="UNKNOWN", last_updated=None, last_command_id=None)
                for device in catalog["devices"]
                if gateway_id is None or device["gateway_id"] == gateway_id
            ]
        }
