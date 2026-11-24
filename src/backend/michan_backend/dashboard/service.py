"""Dashboard transactions and authorization; explicit trusted reads for internal adapters."""

import logging
import secrets
from datetime import datetime
from hashlib import sha256
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import (
    DataIntegrityError,
    StorageUnavailable,
    without_mutation,
    write_transaction,
)
from michan_backend.common.errors import Problem
from michan_backend.identity.repository import valid_session

from . import chart, history, ingestion, repository, snapshot
from .canonical import canonical, identifier
from .connection_memory import InMemoryConnectionObservations
from .domain import aware, validate_observation
from .ports import (
    ConfirmedObservation,
    ConnectionObservationPort,
    ConnectionObservationUnavailable,
    ConnectionStatus,
    TelemetryEvent,
)
from .provisioning import validate
from .responses import stamp
from .schemas import (
    HistoryResponse,
    IngestionResult,
    ItemsResponse,
    LatestResponse,
    QueryPairs,
    history_query,
)

ProvisionResult = Literal["CREATED", "NO_CHANGE", "CATALOG_CONFLICT"]
ObservationResult = Literal["IGNORED", "NO_CHANGE", "SOURCE_CONFLICT", "RECORDED"]


class DashboardService:
    """Coordinate authorized dashboard reads and guarded trusted ingestion/provisioning."""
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

    def ingest(self, payload: TelemetryEvent | str | bytes) -> IngestionResult:
        """Trusted internal ingress. The transport owns authentication."""
        attempt = ingestion.prepare_ingestion(payload, self.clock.utcnow())

        return self.ingest_prepared(attempt)

    def ingest_prepared(self, attempt: ingestion.IngestionAttempt) -> IngestionResult:
        """Persist an admitted attempt without restamping it after queue/SQL delay."""
        try:
            return write_transaction(
                self.sessions,
                lambda session: ingestion.ingest(
                    session,
                    attempt,
                    self.settings.gateway_id
                ),
                max_attempts=self.settings.db_tx_max_attempts,
            )
        except DataIntegrityError:
            return {
                "disposition": "DATA_INTEGRITY_ERROR",
                "attempt_id": attempt.attempt_id
            }
        except Problem as error:
            return {"disposition": error.code, "attempt_id": attempt.attempt_id}
        except (DBAPIError, StorageUnavailable):
            logging.getLogger(__name__).warning(
                "STORAGE_UNAVAILABLE attempt_id=%s",
                attempt.attempt_id
            )
            return {
                "disposition": "STORAGE_UNAVAILABLE",
                "attempt_id": attempt.attempt_id
            }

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
            high_water = getattr(self.connections, "observation_high_water", None)
            pending = high_water(gateway["gateway_id"]) if high_water else None
            if pending is not None:
                last_seen = max(last_seen, pending) if last_seen else pending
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
        """Authorize a user and return confirmed device/override projections."""
        with self.sessions() as session:
            self._authorize(session, digest)
            return self._devices(session, gateway_id)

    def trusted_devices(self, *, gateway_id: str | None = None) -> ItemsResponse:
        """Read devices for an internal adapter without supplying HTTP authorization."""
        with self.sessions() as session:
            return self._devices(session, gateway_id)

    def _devices(self, session: Session, gateway_id: str | None) -> ItemsResponse:
        """Combine catalog, confirmed observations and live command safety overlays."""
        from michan_backend.commands.control import unknown_alert
        from michan_backend.commands.models import DeviceControl
        _, catalog, _ = repository.readiness(session, self.settings.gateway_id)
        rows = repository.read_devices(session)
        if {device["device_id"] for device, _ in rows} != {
            device["device_id"] for device in catalog["devices"]
        }:
            raise DataIntegrityError()

        items = []
        for device, observation in rows:
            control = session.get(DeviceControl, device["device_id"])
            runtime = getattr(self, "commands", None)
            if observation:
                try:
                    validate_observation(observation, device)
                except (ValueError, TypeError):
                    raise DataIntegrityError() from None

            items.append(
                dict(
                    device,
                    confirmed_state=observation["state"] if observation else "UNKNOWN",
                    last_updated=stamp(observation["observed_at"])
                    if observation
                    else None,
                    last_command_id=observation["last_command_id"]
                    if observation
                    else None,
                    manual_override_until=stamp(control.manual_override_until),
                    last_updated_source=observation["observed_time_source"] if observation else None,
                    led_alert=(runtime.led_projection(session, device["device_id"]) if runtime else unknown_alert())
                    if device["type"] == "LED" else None,
                )
            )

        return {
            "items": [
                item
                for item in items
                if gateway_id is None or item["gateway_id"] == gateway_id
            ]
        }

    def latest(
        self,
        *,
        digest: str,
        gateway_id: str | None = None,
        sensor_id: str | None = None,
    ) -> LatestResponse:
        """Authorize a user and return the current sensor quantity snapshot."""
        with self.sessions() as session:
            self._authorize(session, digest)
            return self._latest(session, gateway_id, sensor_id)

    def trusted_latest(
        self,
        *,
        gateway_id: str | None = None,
        sensor_id: str | None = None
    ) -> LatestResponse:
        """Read current sensor evidence for trusted internal producers."""
        with self.sessions() as session:
            return self._latest(session, gateway_id, sensor_id)

    def _latest(
        self,
        session: Session,
        gateway_id: str | None,
        sensor_id: str | None
    ) -> LatestResponse:
        """Read and project all current/error quantities against one evaluation timestamp."""
        evaluated_at = self.clock.utcnow()
        _, catalog, _ = repository.readiness(session, self.settings.gateway_id)
        rows, threshold = repository.read_latest_rows(
            session,
            empty_catalog=not catalog["sensors"]
        )

        return snapshot.latest(
            catalog,
            rows,
            threshold,
            evaluated_at,
            gateway_id=gateway_id,
            sensor_id=sensor_id,
        )

    def history(self, pairs: QueryPairs = (), *, digest: str) -> HistoryResponse:
        """Authorize the caller and bind history continuation tokens to that subject."""
        with self.sessions() as session:
            subject = self._authorize(session, digest)
            return self._history(session, pairs, subject)

    def chart(self, pairs: QueryPairs, *, digest: str) -> dict[str, Any]:
        """Authorize a bounded chart read and select representative samples in SQL."""
        return chart.read_chart(self, pairs, digest=digest)

    def trusted_history(
        self,
        pairs: QueryPairs = (),
        *,
        subject: str
    ) -> HistoryResponse:
        """Subject binds the cursor but does not supply HTTP authorization."""
        with self.sessions() as session:
            return self._history(session, pairs, subject)

    def _history(
        self,
        session: Session,
        pairs: QueryPairs,
        subject: str
    ) -> HistoryResponse:
        """Validate history input and read a stable catalog-bound page."""
        query = history_query(pairs, self.clock.utcnow())
        metadata, catalog, _ = repository.readiness(session, self.settings.gateway_id)

        return history.history(session, metadata, catalog, query, subject=subject)

    def record_connection(
        self,
        gateway_id: str,
        status: ConnectionStatus,
        observed_at: datetime
    ) -> None:
        """Persist trusted liveness evidence and update the injected observation port."""
        identifier(gateway_id, 64)
        aware(observed_at)
        if status not in {"ONLINE", "OFFLINE"}:
            raise ValueError("Invalid connection evidence")

        self.persist_last_seen(gateway_id, observed_at)
        self.connections.record(gateway_id, status, observed_at)

    def persist_last_seen(self, gateway_id: str, observed_at: datetime) -> None:
        """Persistence only; production publishes trusted evidence before SQL."""
        identifier(gateway_id, 64)
        aware(observed_at)

        def operation(session: Session) -> None:
            """Advance the Gateway watermark monotonically or roll back an older observation."""
            _, catalog, _ = repository.readiness(session, self.settings.gateway_id)
            if gateway_id != catalog["gateway"]["gateway_id"]:
                raise ValueError("Unknown gateway")

            previous = repository.read_last_seen(session, gateway_id)
            if previous is not None and previous >= observed_at:
                return without_mutation(None)

            repository.store_last_seen(
                session,
                gateway_id,
                observed_at,
                exists=previous is not None
            )

        write_transaction(
            self.sessions,
            operation,
            max_attempts=self.settings.db_tx_max_attempts
        )

    def record_confirmed(self, value: ConfirmedObservation) -> ObservationResult:
        """Apply a trusted mock observation through guarded source-order validation."""
        identifier(value["device_id"])

        def operation(session: Session) -> ObservationResult:
            """Update confirmed state only when the incoming source observation advances it."""
            repository.readiness(session, self.settings.gateway_id)
            result = repository.record_confirmed_in_session(session, value)

            return result if result == 'RECORDED' else without_mutation(result)

        return write_transaction(
            self.sessions,
            operation,
            max_attempts=self.settings.db_tx_max_attempts
        )
