"""Fresh-telemetry automation rules and transactional suggestion lifecycle."""

import json
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from michan_backend.commands.models import DeviceControl
from michan_backend.commands.ports import AdmissionResources
from michan_backend.commands.schemas import INTENTS
from michan_backend.common.db import (
    DataIntegrityError,
    StorageUnavailable,
    without_mutation,
)
from michan_backend.common.errors import Problem
from michan_backend.common.listing import page
from michan_backend.dashboard import ingestion
from michan_backend.dashboard.ingestion import IngestionAttempt
from michan_backend.dashboard.models import DashboardDevice, DeviceConfirmedObservation
from michan_backend.dashboard.responses import stamp
from michan_backend.dashboard.schemas import IngestionResult
from michan_backend.recommender.contract import Recommendation
from michan_backend.system_settings.repository import read_snapshot

from .models import FlowWatermark, Suggestion

if TYPE_CHECKING:
    from michan_backend.alerts.service import AlertService
    from michan_backend.commands.recovery import CommandRuntime
    from michan_backend.dashboard.service import DashboardService


def dto(row: Suggestion) -> dict[str, Any]:
    """Project a suggestion with serialized timestamps and decision provenance."""
    result = {
        name: stamp(value) if hasattr(value, "tzinfo") else value
        for name in (
            "suggestion_id",
            "source",
            "device_id",
            "intent",
            "created_at",
            "expires_at",
            "status",
            "version",
            "decided_by",
            "decided_at",
            "cmd_id",
            "reason",
        )
        for value in [getattr(row, name)]
    }
    recommendation = json.loads(row.recommendation_payload) if row.recommendation_payload else None
    result["recommendation"] = recommendation
    result["commands"] = json.loads(row.action_results) if row.action_results else []
    if recommendation and len(recommendation["actions"]) > 1:
        result["device_id"] = result["intent"] = None
    return result


class AutomationService:
    """Evaluate fresh telemetry rules and manage guarded suggestion decisions."""
    def __init__(
        self,
        commands: CommandRuntime,
        dashboard: DashboardService,
        alerts: AlertService
    ) -> None:
        """Bind shared command, dashboard and alert services for atomic rule evaluation."""
        self.commands, self.dashboard, self.alerts = commands, dashboard, alerts


    def settings(self, session: Session) -> dict[str, Any]:
        """Read validated home settings inside the caller's transaction."""
        return read_snapshot(session, self.commands.settings.gateway_id)


    def expire(self, session: Session) -> int:
        """Materialize pending suggestions whose TTL elapsed; return the changed count."""
        now = self.commands.clock.utcnow()
        count = 0
        for row in session.scalars(
            select(Suggestion).where(
                Suggestion.status == "PENDING",
                Suggestion.expires_at <= now
            )
        ):
            row.status = "EXPIRED"
            row.version += 1
            count += 1

        return count


    def sweep_expired(self) -> None:
        """Expire suggestions under the guard, rolling back when nothing changed."""
        def operation(session: Session) -> None:
            """Avoid committing a guard-only mutation when no suggestion expired."""
            if not self.expire(session):
                return without_mutation(None)

        return self.commands.transaction(operation)


    def temperature(self, session: Session) -> Decimal | int | None:
        """Return the sole fresh valid temperature, or None when evidence is ambiguous."""
        snapshot = self.dashboard._latest(session, None, None)
        values = [
            s["quantities"]["temperature"]
            for s in snapshot["items"]
            if s["quantities"]["temperature"]["quality"] != "NOT_APPLICABLE"
        ]
        if len(values) != 1:
            return None

        value = values[0]

        return (
            value["value"]
            if value["quality"] == "VALID"
            and value["freshness"] == "FRESH"
            and value["error"] is None
            else None
        )


    def allowed(self, session: Session, device_id: str, intent: str, source: str) -> bool:
        """Recheck automatic execution policy against current settings and observations."""
        settings = self.settings(session)
        observation = session.get(DeviceConfirmedObservation, device_id)
        target = next(
            (key[1] for key, value in INTENTS.items() if value == intent), None
        )
        if (
            settings["automation_mode"] != "Auto"
            or observation is None
            or observation.state not in {"ON", "OFF"}
            or observation.state == target
            or self.commands.auto_blocked(session, device_id)
            or intent in {"OPEN_DOOR", "CLOSE_DOOR"}
        ):
            return False

        if source == "TEMP_RULE" or intent == "TURN_OFF_FAN":
            temperature = self.temperature(session)
            if temperature is None:
                return False

            hot = temperature > Decimal(settings["temperature_threshold_tenths"]) / 10

            return (
                (hot and observation.state == "OFF" and intent == "TURN_ON_FAN")
                if source == "TEMP_RULE"
                else not hot
            )

        return intent in {
            "TURN_ON_FAN",
            "TURN_OFF_FAN",
            "TURN_ON_LIGHT",
            "TURN_OFF_LIGHT",
        }


    def suggest(
        self,
        session: Session,
        resources: AdmissionResources,
        *,
        device_id: str,
        intent: str,
        source: str,
        trigger: str,
        recommendation: Recommendation | None = None,
    ) -> Suggestion | None:
        """Deduplicate a proposal and apply Auto-mode policy in the same transaction."""
        if intent not in INTENTS.values() or source not in {"TEMP_RULE", "RECOMMENDER"}:
            return None

        kind, target = next(k for k, v in INTENTS.items() if v == intent)
        device = session.get(DashboardDevice, device_id)
        if device is None or device.type != kind:
            return None

        if recommendation is not None:
            self.validate_recommendation(session, recommendation)

        existing = session.scalar(
            select(Suggestion).where(
                Suggestion.source == source,
                Suggestion.trigger_key == trigger,
                Suggestion.device_id == device_id,
                Suggestion.intent == intent,
            )
        )
        if existing is not None:
            return existing

        now = self.commands.clock.utcnow()
        # A recent decision has the same TTL cooldown as its original suggestion.
        recent = session.scalar(
            select(Suggestion)
            .where(
                Suggestion.source == source,
                Suggestion.device_id == device_id,
                Suggestion.intent == intent,
                Suggestion.expires_at > now,
            )
            .limit(1)
        )
        if recent is not None and recommendation is None:
            return recent

        settings = self.settings(session)
        row = Suggestion(
            suggestion_id=str(uuid4()),
            source=source,
            trigger_key=trigger,
            device_id=device_id,
            intent=intent,
            created_at=now,
            expires_at=now + timedelta(seconds=settings["suggestion_ttl_seconds"]),
            status="PENDING",
            version=1,
            recommendation_payload=recommendation.model_dump_json() if recommendation else None,
        )
        session.add(row)
        session.flush()
        confirm = recommendation is not None and (
            recommendation.requires_confirmation or recommendation.type == "ACTION_SCENARIO"
            or any(a.intent in {"OPEN_DOOR", "CLOSE_DOOR"} for a in recommendation.actions)
        )
        if not confirm and settings["automation_mode"] == "Auto" and intent not in {
            "OPEN_DOOR",
            "CLOSE_DOOR",
        }:
            if not self.allowed(session, device_id, intent, source):
                row.status, row.reason = "SKIPPED", "POLICY_BLOCKED"
            else:
                try:
                    command = self.commands.admit(
                        session,
                        resources,
                        device_id=device_id,
                        target=target,
                        source=source,
                        suggestion_id=row.suggestion_id,
                        extend_override=False,
                    )
                except Problem as error:
                    if error.code != "COMMAND_CAPACITY_UNAVAILABLE":
                        raise

                    row.status, row.reason = "SKIPPED", error.code
                else:
                    row.cmd_id = command.cmd_id
                    row.action_results = json.dumps([{"device_id": device_id, "cmd_id": command.cmd_id}])
                    row.status = (
                        "AUTO_DISPATCHED"
                        if command.accepted_at is not None
                        else "SKIPPED"
                    )
                    row.reason = command.error_code

            row.version += 1

        return row

    def validate_recommendation(self, session: Session, recommendation: Recommendation) -> None:
        """Check the entire group against the current backend catalog before any write."""
        for action in recommendation.actions:
            kind, _ = next(k for k, v in INTENTS.items() if v == action.intent)
            device = session.get(DashboardDevice, action.device_id)
            if device is None or device.type != kind:
                raise Problem("VALIDATION_ERROR")

    def ingest(self, attempt: IngestionAttempt) -> IngestionResult:
        """Commit telemetry, watermarks, alerts and derived proposals atomically."""
        def operation(session: Session, resources: AdmissionResources) -> IngestionResult:
            """Ingest once, advance fresh-sample watermarks and evaluate temperature rules."""
            result = ingestion.ingest(
                session,
                attempt,
                self.commands.settings.gateway_id
            )
            if result["disposition"] != "ACCEPTED":
                return result

            self.expire(session)
            samples = session.info.get("current_samples", [])
            settings = self.settings(session)
            now = self.commands.clock.utcnow()
            measured = attempt.value["measured_at"]
            if (
                not 0
                <= (now - measured).total_seconds()
                <= settings["max_sensor_age_seconds"]
            ):
                return result

            for quantity in samples:
                key = attempt.value["sensor_id"] + ":" + quantity["quantity"]
                watermark = session.get(FlowWatermark, key)
                if watermark is not None and measured <= watermark.measured_at:
                    continue

                if watermark is None:
                    session.add(FlowWatermark(source_id=key, measured_at=measured))
                else:
                    watermark.measured_at = measured

                self.alerts.sensor(
                    session,
                    attempt.value["sensor_id"],
                    quantity,
                    settings
                )
                if (
                    quantity["quantity"] != "temperature"
                    or quantity["quality"] != "VALID"
                ):
                    continue

                if (
                    Decimal(quantity["value_text"])
                    <= Decimal(settings["temperature_threshold_tenths"]) / 10
                ):
                    continue

                fans = session.scalars(
                    select(DashboardDevice).where(DashboardDevice.type == "FAN")
                ).all()
                for device in fans:
                    observation = session.get(
                        DeviceConfirmedObservation,
                        device.device_id
                    )
                    control = session.get(DeviceControl, device.device_id)
                    if (
                        observation is not None
                        and observation.state == "OFF"
                        and not control.active_cmd_id
                        and not self.commands.auto_blocked(session, device.device_id)
                    ):
                        self.suggest(
                            session,
                            resources,
                            device_id=device.device_id,
                            intent="TURN_ON_FAN",
                            source="TEMP_RULE",
                            trigger=attempt.value["gateway_id"]
                            + ":"
                            + attempt.value["event_id"],
                        )

            return result

        try:
            return self.commands.commit(operation)
        except DataIntegrityError:
            return {
                "disposition": "DATA_INTEGRITY_ERROR",
                "attempt_id": attempt.attempt_id,
            }
        except Problem as error:
            return {"disposition": error.code, "attempt_id": attempt.attempt_id}
        except DBAPIError, StorageUnavailable:
            return {
                "disposition": "STORAGE_UNAVAILABLE",
                "attempt_id": attempt.attempt_id,
            }


    def read(self, query: tuple[str, int, int], *, digest: str) -> dict[str, Any]:
        """Authorize, expire pending proposals and return a consistent filtered page."""
        def operation(session: Session) -> dict[str, Any]:
            """Materialize expiration before counting and projecting the requested page."""
            self.commands.authorize(session, digest)
            self.commands._ready(session)
            self.expire(session)
            session.flush()

            return page(session, Suggestion, *query, Suggestion.suggestion_id, dto)

        return self.commands.transaction(operation)


    def decide(self, suggestion_id: str, decision: str, *, digest: str) -> dict[str, Any]:
        """Confirm or decline a pending proposal with transactional TTL and role checks."""
        def operation(session: Session, resources: AdmissionResources) -> dict[str, Any]:
            """Deduplicate the decision and admit any confirmed command before saving it."""
            user = self.commands.authorize(session, digest)
            row = session.get(Suggestion, suggestion_id)
            if row is None:
                raise Problem("SUGGESTION_NOT_FOUND")

            if (
                row.status == "CONFIRMED"
                and decision == "CONFIRM"
                or row.status == "DECLINED"
                and decision == "DECLINE"
            ):
                return without_mutation(dto(row))

            if (
                row.status == "EXPIRED"
                or row.status == "PENDING"
                and self.commands.clock.utcnow() >= row.expires_at
            ):
                # Expiry is checked at the decision boundary even if the timer is late.
                raise Problem("SUGGESTION_EXPIRED")

            if row.status != "PENDING":
                raise Problem("SUGGESTION_DECISION_CONFLICT")

            if decision == "CONFIRM":
                recommendation = (Recommendation.model_validate_json(row.recommendation_payload)
                                  if row.recommendation_payload else None)
                if recommendation:
                    self.validate_recommendation(session, recommendation)
                actions = ([(a.device_id, a.intent) for a in recommendation.actions]
                           if recommendation else [(row.device_id, row.intent)])
                results = []
                for device_id, intent in actions:
                    _, target = next(k for k, v in INTENTS.items() if v == intent)
                    command = self.commands.admit(
                        session, resources, device_id=device_id, target=target,
                        source="RECOMMENDER" if row.source == "RECOMMENDER" else "SUGGESTION_CONFIRM",
                        approval_mode="CONFIRMED", user_id=user.user_id,
                        recognition="CONTEXT", suggestion_id=row.suggestion_id,
                        extend_override=self.settings(session)["confirm_override_enabled"],
                    )
                    if len(actions) > 1 and command.accepted_at is None:
                        # Roll back every admission/reservation: never execute only
                        # a prefix of a group because another action is blocked.
                        raise Problem(command.error_code)
                    results.append({"device_id": device_id, "cmd_id": command.cmd_id})
                row.action_results = json.dumps(results)
                row.cmd_id = results[0]["cmd_id"] if len(results) == 1 else None
                row.reason = command.error_code

            row.status = "CONFIRMED" if decision == "CONFIRM" else "DECLINED"
            row.decided_by = user.user_id
            row.decided_at = self.commands.clock.utcnow()
            row.version += 1

            return dto(row)

        return self.commands.commit(operation)
