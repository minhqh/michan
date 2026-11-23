from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from michan_backend.automation.models import Suggestion
from michan_backend.commands.models import Command, CommandEvidence
from michan_backend.common.errors import Problem
from michan_backend.recommender.client import RecommendUnavailable
from michan_backend.recommender.contract import Schedule
from michan_backend.recommender.history import read_history
from michan_backend.recommender.models import RecommendationRule
from michan_backend.recommender.service import (
    LOCAL_ZONE,
    RecommenderService,
    next_occurrence,
)
from tests.integration.test_core_flows import headers
from tests.recommender_support import item, ready, response, successful


def advance(clock, seconds):
    clock.advance(wall_seconds=seconds, monotonic_ns=int(seconds * 1000000000))


def soon(clock, **changes):
    local = (clock.utcnow() + timedelta(minutes=1)).astimezone(LOCAL_ZONE)
    return item(schedule={"hour": local.hour, "suggested_minute": local.minute,
                          "suggested_time": local.strftime("%H:%M"), "day_scope": "ALL_DAYS"},
                **changes)


def rows(sessions, model):
    with sessions() as session:
        return session.scalars(select(model)).all()


def test_scenario_cooldown_concurrency_restart_and_expiry(auth_app, dashboard, db_sessions, fake_clock):
    service = auth_app.state.recommender
    result = ready(item("ACTION_SCENARIO"))
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: service.accept(result), range(2)))
    first = rows(db_sessions, Suggestion)
    assert len(first) == 1 and first[0].status == "PENDING"
    restarted = RecommenderService(auth_app.state.automation)
    restarted.accept(result)
    assert len(rows(db_sessions, Suggestion)) == 1
    cooldown = rows(db_sessions, RecommendationRule)[0].cooldown_until
    advance(fake_clock, (cooldown - fake_clock.utcnow()).total_seconds())
    restarted.accept(result)
    second = rows(db_sessions, Suggestion)
    assert len(second) == 2 and len({r.trigger_key for r in second}) == 2
    assert rows(db_sessions, Command) == []


@pytest.mark.parametrize("door,require", [(True, False), (False, True)])
def test_future_schedule_never_runs_on_arrival_and_requires_confirmation_in_auto(
    auth_app, auth_client, dashboard, db_sessions, fake_clock, door, require
):
    h = headers(auth_client)
    assert auth_client.patch("/api/v1/system-settings", headers=h,
        json={"expected_version": 1, "automation_mode": "Auto"}).status_code == 200
    proposal = soon(fake_clock, device="servo-01" if door else "fan-01",
                    intent="OPEN_DOOR" if door else "TURN_ON_FAN", requires_confirmation=require)
    service = auth_app.state.recommender
    service.accept(ready(proposal))
    assert rows(db_sessions, Suggestion) == rows(db_sessions, Command) == []
    rule = rows(db_sessions, RecommendationRule)[0]
    assert rule.next_due_at > fake_clock.utcnow()
    advance(fake_clock, (rule.next_due_at - fake_clock.utcnow()).total_seconds())
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: service.tick(), range(2)))
    suggestions = rows(db_sessions, Suggestion)
    assert len(suggestions) == 1 and suggestions[0].status == "PENDING"
    assert rows(db_sessions, Command) == []
    RecommenderService(auth_app.state.automation).tick()
    assert len(rows(db_sessions, Suggestion)) == 1


def test_missed_schedule_is_not_replayed(auth_app, dashboard, db_sessions, fake_clock):
    service = auth_app.state.recommender
    service.accept(ready(soon(fake_clock)))
    due = rows(db_sessions, RecommendationRule)[0].next_due_at
    advance(fake_clock, (due - fake_clock.utcnow()).total_seconds() + 61)
    service.tick()
    assert rows(db_sessions, Suggestion) == []
    assert rows(db_sessions, RecommendationRule)[0].next_due_at > fake_clock.utcnow()


def test_minute_drift_cannot_repeat_same_day_and_expired_rule_cannot_fire(
    auth_app, dashboard, db_sessions, fake_clock
):
    service = auth_app.state.recommender
    proposal = soon(fake_clock)
    service.accept(ready(proposal))
    rule = rows(db_sessions, RecommendationRule)[0]
    advance(fake_clock, (rule.next_due_at - fake_clock.utcnow()).total_seconds())
    service.tick()
    assert len(rows(db_sessions, Suggestion)) == 1
    schedule = dict(proposal["schedule"])
    schedule["suggested_minute"] += 1
    assert schedule["suggested_minute"] < 60
    schedule["suggested_time"] = f'{schedule["hour"]:02d}:{schedule["suggested_minute"]:02d}'
    service.accept(ready(proposal | {"schedule": schedule, "recommendation_id": "new-estimate"}))
    assert len(rows(db_sessions, RecommendationRule)) == 1
    advance(fake_clock, 60)
    service.tick()
    assert len(rows(db_sessions, Suggestion)) == 1
    rule = rows(db_sessions, RecommendationRule)[0]
    advance(fake_clock, (rule.valid_until - fake_clock.utcnow()).total_seconds())
    service.tick()
    assert len(rows(db_sessions, Suggestion)) == 1
    assert rows(db_sessions, RecommendationRule)[0].next_due_at is None


@pytest.mark.parametrize("scope,after,expected", [
    ("ALL_DAYS", "2026-11-20T00:15:00+00:00", "2026-11-21T00:15:00+00:00"),
    ("WEEKDAYS", "2026-11-20T00:15:00+00:00", "2026-11-23T00:15:00+00:00"),
    ("WEEKENDS", "2026-11-22T00:15:00+00:00", "2026-11-28T00:15:00+00:00"),
])
def test_schedule_timezone_scope(scope, after, expected):
    schedule = Schedule(hour=7, suggested_minute=15, suggested_time="07:15", day_scope=scope)
    assert next_occurrence(schedule, datetime.fromisoformat(after)).isoformat() == expected


def test_invalid_second_action_rejects_entire_response(auth_app, dashboard, db_sessions):
    group = item("ACTION_SCENARIO")
    group["actions"][1] = {"device_id": "led-01", "intent": "OPEN_DOOR", "action_key": "led-01:OPEN_DOOR"}
    with pytest.raises(Problem, match="VALIDATION_ERROR"):
        auth_app.state.recommender.accept(ready(item(), group | {"rank": 2, "recommendation_id": "group"}))
    assert rows(db_sessions, RecommendationRule) == rows(db_sessions, Suggestion) == []


def test_rank_order_and_normal_empty_results_leave_rules_unchanged(auth_app, dashboard, db_sessions, fake_clock):
    result = ready(item("ACTION_SCENARIO", rank=2, recommendation_id="scenario"), item(rank=1))
    service = auth_app.state.recommender
    service.accept(result)
    before = [(r.rule_key, r.next_due_at, r.last_seen_at, r.cooldown_until) for r in rows(db_sessions, RecommendationRule)]
    from michan_backend.recommender.contract import RecommendResponse
    advance(fake_clock, 1)
    for status in ("COLD_START", "INSUFFICIENT_DATA", "NO_PATTERNS", "EMPTY"):
        service.accept(RecommendResponse.model_validate(response(status=status)))
    assert before == [(r.rule_key, r.next_due_at, r.last_seen_at, r.cooldown_until) for r in rows(db_sessions, RecommendationRule)]


def test_history_execution_time_timezone_sources_and_limit(dashboard, db_sessions, fake_clock, monkeypatch):
    now = fake_clock.utcnow()
    at = (now - timedelta(days=1)).astimezone(LOCAL_ZONE)
    with db_sessions.begin() as session:
        legacy = Suggestion(suggestion_id=str(uuid4()), source="RECOMMENDER", trigger_key="old",
                            device_id="fan-01", intent="TURN_ON_FAN", created_at=at,
                            expires_at=at + timedelta(minutes=1), status="CONFIRMED", version=2)
        session.add(legacy)
        session.flush()
        ids = [successful(session, at, 1),
               successful(session, at, 2, source="SUGGESTION_CONFIRM", suggestion_id=legacy.suggestion_id),
               successful(session, at, 3, source="RECOMMENDER"),
               successful(session, at, 4, source="TEMP_RULE")]
        successful(session, at, 5, clock_quality="UNTRUSTED")
        successful(session, now - timedelta(days=15), 6)
        successful(session, now, 7)
        missing = successful(session, at, 8)
        session.scalar(select(CommandEvidence).where(CommandEvidence.cmd_id == missing)).applied_at = None
    with db_sessions() as session:
        history = read_history(session, now)
        assert {r["command_id"] for r in history} == set(ids)
        assert {r["source"] for r in history} == {"VOICE", "RECOMMENDER", "TEMP_RULE"}
        assert all(datetime.fromisoformat(r["timestamp"]) == at for r in history)
        assert all(datetime.fromisoformat(r["timestamp"]).tzinfo == UTC for r in history)
        assert session.get(Command, ids[1]).command_source == "SUGGESTION_CONFIRM"
        monkeypatch.setattr("michan_backend.recommender.history.MAX_HISTORY_ROWS", 3)
        with pytest.raises(RecommendUnavailable, match="HISTORY_TOO_LARGE"):
            read_history(session, now)


def test_confirmed_recommendation_origin_and_idempotency(
    auth_app, auth_client, dashboard, db_sessions, fake_clock
):
    service = auth_app.state.recommender
    service.accept(ready(soon(fake_clock)))
    due = rows(db_sessions, RecommendationRule)[0].next_due_at
    advance(fake_clock, (due - fake_clock.utcnow()).total_seconds())
    service.tick()
    h = headers(auth_client)
    suggestion = rows(db_sessions, Suggestion)[0]
    url = f"/api/v1/suggestions/{suggestion.suggestion_id}/decision"
    first = auth_client.post(url, headers=h, json={"decision": "CONFIRM"})
    assert first.status_code == 200, first.text
    assert auth_client.post(url, headers=h, json={"decision": "CONFIRM"}).json() == first.json()
    with db_sessions() as session:
        command = session.get(Command, first.json()["cmd_id"])
        assert command.command_source == "RECOMMENDER" and command.approval_mode == "CONFIRMED"
        assert command.user_id == first.json()["decided_by"]
        assert command.recognition_source == "CONTEXT"
        assert session.scalar(select(func.count()).select_from(Command)) == 1
