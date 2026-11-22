"""Internal evidence-based history export; never expose an AI history API."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from michan_backend.automation.models import Suggestion
from michan_backend.commands.models import Command, CommandEvidence

from .client import RecommendUnavailable

MAX_HISTORY_ROWS = 5000


def read_history(session: Session, now: datetime) -> list[dict[str, Any]]:
    """Export successful trusted application times, excluding unproven executions.

    The window is [now - 14 days, now). Backend receipt/creation times are not
    execution times. Old confirmed AI commands are reclassified only on export.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Aware observation time required")
    rows = session.execute(
        select(Command.cmd_id, Command.device_id, Command.intent,
               Command.command_source, CommandEvidence.applied_at, Suggestion.source)
        .join(CommandEvidence, CommandEvidence.cmd_id == Command.cmd_id)
        .outerjoin(Suggestion, Suggestion.suggestion_id == Command.suggestion_id)
        .where(Command.executed_status == "SUCCEEDED",
               CommandEvidence.kind == "MICROBIT_ACK",
               CommandEvidence.outcome == "APPLIED",
               CommandEvidence.clock_quality == "TRUSTED",
               CommandEvidence.applied_at >= now - timedelta(days=14),
               CommandEvidence.applied_at < now)
        .order_by(CommandEvidence.applied_at, Command.cmd_id)
        .limit(MAX_HISTORY_ROWS + 1)
    ).all()
    if len(rows) > MAX_HISTORY_ROWS:
        raise RecommendUnavailable("RECOMMENDER_HISTORY_TOO_LARGE")
    return [
        {"command_id": cmd_id, "device_id": device, "intent": intent,
         "timestamp": applied.isoformat(), "status": "SUCCEEDED",
         "source": "RECOMMENDER" if source == "SUGGESTION_CONFIRM"
         and suggestion_source == "RECOMMENDER" else source}
        for cmd_id, device, intent, source, applied, suggestion_source in rows
    ]
