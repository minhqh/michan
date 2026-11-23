"""Deterministic recommendation and execution-evidence fixtures."""

from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from michan_backend.commands.models import Command, CommandEvidence
from michan_backend.recommender.contract import RecommendResponse


def item(kind="TIME_AUTOMATION", device="fan-01", intent="TURN_ON_FAN", **changes):
    actions = [{"device_id": device, "intent": intent, "action_key": f"{device}:{intent}"}]
    if kind == "ACTION_SCENARIO":
        actions.append({"device_id": "led-01", "intent": "TURN_ON_LIGHT",
                        "action_key": "led-01:TURN_ON_LIGHT"})
    return {
        "rank": 1, "recommendation_id": "example-law", "type": kind,
        "device_id": device if kind == "TIME_AUTOMATION" else None,
        "intent": intent if kind == "TIME_AUTOMATION" else None,
        "actions": actions, "score": .95, "score_metric": "pattern_score",
        "reason": "Deterministic fixture", "requires_confirmation": False,
        "schedule": {"hour": 7, "suggested_minute": 15, "suggested_time": "07:15",
                     "day_scope": "ALL_DAYS"} if kind == "TIME_AUTOMATION" else None,
        "signal_sources": ["time_pattern"], "support_count": 14,
    } | changes


def response(*items, status=None):
    status = status or ("READY" if items else "EMPTY")
    return {"status": status, "status_reason": None,
            "recommendations": list(items), "total": len(items),
            "has_recommendations": bool(items), "schema_scope": "INTERNAL_FORMATTER_V1",
            "metadata": {"valid_command_count": {"COLD_START": 0, "INSUFFICIENT_DATA": 5}.get(status, 14)}}


def ready(*items):
    return RecommendResponse.model_validate(response(*(items or [item()])))


def successful(session, at, sequence=1, source="VOICE", device="fan-01",
               intent="TURN_ON_FAN", suggestion_id=None, clock_quality="TRUSTED"):
    cmd_id, ledger = str(uuid4()), str(uuid4())
    door = "DOOR" in intent
    target = {"TURN_ON_FAN": "ON", "TURN_OFF_FAN": "OFF", "TURN_ON_LIGHT": "ON",
              "TURN_OFF_LIGHT": "OFF", "OPEN_DOOR": "OPEN", "CLOSE_DOOR": "CLOSED"}[intent]
    command = Command(
        cmd_id=cmd_id, content_version=1, canonical_content="{}", gateway_id="test-gateway",
        device_id=device, device_type="SERVO" if door else "FAN" if "FAN" in intent else "LED",
        requested_state=target, intent=intent, command_source=source,
        approval_mode="AUTOMATIC" if source in {"RECOMMENDER", "TEMP_RULE"} else "DIRECT",
        recognition_source="NONE", suggestion_id=suggestion_id, executed_status="SUCCEEDED",
        device_sequence=sequence, created_at=at - timedelta(hours=3), accepted_at=at,
        dispatch_started_at=at, dispatch_deadline_at=at + timedelta(seconds=5),
        ack_deadline_at=at + timedelta(seconds=10), completed_at=at + timedelta(seconds=1),
        result_version=3, override_at_accept=at + timedelta(minutes=30),
    )
    session.add(command)
    session.flush()
    session.add(CommandEvidence(
        evidence_id=str(uuid4()), cmd_id=cmd_id, gateway_id="test-gateway", device_id=device,
        device_sequence=sequence, ledger_id=ledger, kind="MICROBIT_ACK", canonical_original="{}",
        content_sha256=sha256(b"{}").hexdigest(), source_revision=sequence,
        original_connection_id=str(uuid4()), original_received_at=at, applied_at=at,
        clock_quality=clock_quality, first_be_received_at=at + timedelta(seconds=1),
        forwarding_connection_id=str(uuid4()), outcome="APPLIED", confirmed_state=target,
        durably_stored_at=at, backend_committed_at=at + timedelta(seconds=1),
    ))
    session.flush()
    return cmd_id
