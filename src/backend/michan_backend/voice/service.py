"""Text recognition orchestration with durable request ownership and command reuse."""

import json
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from michan_backend.commands.ports import AdmissionResources
from michan_backend.commands.schemas import INTENTS, project
from michan_backend.common.db import without_mutation
from michan_backend.common.errors import Problem
from michan_backend.dashboard.models import DashboardDevice
from michan_backend.dashboard.responses import numeric_json

from .adapter import NLPAdapter, NLPUnavailable
from .models import VoiceRequest
from .schemas import VoiceInput, normalize

if TYPE_CHECKING:
    from michan_backend.commands.recovery import CommandRuntime
    from michan_backend.dashboard.service import DashboardService

FALLBACK = {
    "b\u1eadt qu\u1ea1t": "TURN_ON_FAN",
    "t\u1eaft qu\u1ea1t": "TURN_OFF_FAN",
    "b\u1eadt \u0111\u00e8n": "TURN_ON_LIGHT",
    "t\u1eaft \u0111\u00e8n": "TURN_OFF_LIGHT",
    "m\u1edf c\u1eeda": "OPEN_DOOR",
    "\u0111\u00f3ng c\u1eeda": "CLOSE_DOOR",
    "xem m\u00f4i tr\u01b0\u1eddng": "GET_ENV_STATUS",
}


class VoiceService:
    """Coordinate voice idempotency, NLP/fallback and shared command admission."""
    def __init__(
        self,
        commands: CommandRuntime,
        dashboard: DashboardService,
        adapter: NLPAdapter
    ) -> None:
        """Bind recognition/domain services and create a process identity for request recovery."""
        self.commands, self.dashboard, self.adapter = commands, dashboard, adapter
        self.process_id = str(uuid4())

    def result(self, session: Session, row: VoiceRequest) -> tuple[dict[str, Any], int]:
        """Reload a saved result and refresh any linked command's effective status."""
        value = json.loads(row.response, parse_float=Decimal)
        if row.cmd_id:
            from michan_backend.commands.models import Command

            command = session.get(Command, row.cmd_id)
            value["command"] = project(command, self.commands.deadline_now(command))

            return value, 202 if value["command"][
                "executed_status"
            ] == "PENDING" else 409 if value["command"][
                "executed_status"
            ] == "REJECTED" else 200

        return value, row.status_code

    def execute(self, value: dict[str, Any], *, digest: str) -> tuple[dict[str, Any], int]:
        """Claim a request, recognize outside SQL and persist one terminal result."""
        value = VoiceInput.model_validate(value)

        def claim(session: Session) -> tuple[tuple[str, str], tuple[dict[str, Any], int] | None]:
            """Own recognition or return the existing request's terminal receipt."""
            user = self.commands.authorize(session, digest)
            self.commands._ready(session)
            key = (user.user_id, value.client_request_id)
            row = session.get(VoiceRequest, key)
            if row is not None:
                if row.text != value.text:
                    raise Problem("REQUEST_ID_CONFLICT")

                if row.state == "COMPLETE":
                    return without_mutation((key, self.result(session, row)))

                if row.process_id == self.process_id:
                    raise Problem("VOICE_IN_PROGRESS")

                self.finish(row, {"error_code": "VOICE_INTERRUPTED"}, 409)

                return key, self.result(session, row)

            session.add(
                VoiceRequest(
                    user_id=user.user_id,
                    request_id=value.client_request_id,
                    text=value.text,
                    state="PROCESSING",
                    process_id=self.process_id,
                    created_at=self.commands.clock.utcnow(),
                )
            )

            return key, None

        key, existing = self.commands.transaction(claim)
        if existing is not None:
            return existing

        recognition = "AI"
        try:
            intent, confidence = self.adapter.recognize(value.text)
            error = (
                "VOICE_UNKNOWN"
                if intent == "UNKNOWN"
                else "VOICE_LOW_CONFIDENCE"
                if confidence < 0.6
                else None
            )
        except NLPUnavailable:
            intent = FALLBACK.get(normalize(value.text))
            confidence = None
            recognition = "RULE_FALLBACK"
            error = None if intent else "VOICE_UNRECOGNIZED"

        def complete(
            session: Session,
            resources: AdmissionResources
        ) -> tuple[dict[str, Any], int]:
            """Authorize again and atomically save the environment or command result."""
            user = self.commands.authorize(session, digest)
            row = session.get(VoiceRequest, key)
            if row.state == "COMPLETE":
                return without_mutation(self.result(session, row))

            if error:
                result, status = {"error_code": error}, 422
            elif intent == "GET_ENV_STATUS":
                result, status = (
                    {
                        "kind": "ENV_STATUS",
                        "environment": self.dashboard._latest(session, None, None),
                    },
                    200,
                )
            else:
                kind, target = next(
                    (k for k, v in INTENTS.items() if v == intent), (None, None)
                )
                devices = session.scalars(
                    select(DashboardDevice).where(DashboardDevice.type == kind)
                ).all()
                if len(devices) != 1:
                    result, status = {"error_code": "VOICE_DEVICE_AMBIGUOUS"}, 422
                else:
                    command = self.commands.admit(
                        session,
                        resources,
                        device_id=devices[0].device_id,
                        target=target,
                        source="VOICE",
                        user_id=user.user_id,
                        recognition=recognition,
                        confidence=confidence,
                        raw_text=value.text,
                    )
                    row.cmd_id = command.cmd_id
                    result = {
                        "kind": "COMMAND",
                        "command": project(
                            command,
                            self.commands.deadline_now(command)
                        ),
                    }
                    status = 202 if command.executed_status == "PENDING" else 409

            self.finish(row, result, status)

            return result, status

        try:
            return self.commands.commit(complete)
        except Exception:
            # A failed acceptance transaction cannot contain a command. Preserve a
            # terminal receipt so a retry never reruns recognition or execution.
            def fail(session: Session) -> None:
                """Mark an unfinished claimed request as interrupted after an acceptance failure."""
                row = session.get(VoiceRequest, key)
                if row and row.state == "PROCESSING":
                    self.finish(row, {"error_code": "VOICE_INTERRUPTED"}, 409)

            self.commands.transaction(fail)
            raise

    def finish(self, row: VoiceRequest, result: dict[str, Any], status: int) -> None:
        """Store the terminal response/status and completion time in the caller's transaction."""
        row.state = "COMPLETE"
        row.completed_at = self.commands.clock.utcnow()
        row.status_code = status
        row.response = numeric_json(result)
