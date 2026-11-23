"""Persist AI laws, materialize due occurrences and reuse the command pipeline."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from michan_backend.automation.service import AutomationService
from michan_backend.commands.ports import AdmissionResources
from michan_backend.common.db import without_mutation

from .client import RecommendUnavailable
from .contract import Recommendation, RecommendResponse, Schedule
from .history import read_history
from .models import RecommendationRule

LOCAL_ZONE = ZoneInfo("Asia/Ho_Chi_Minh")
MAX_RULES = 500
DUE_GRACE_SECONDS = 60


def next_occurrence(schedule: Schedule, after: datetime) -> datetime:
    """Find the next strictly future local occurrence, including weekday scope."""
    if after.tzinfo is None or after.utcoffset() is None:
        raise ValueError("Aware schedule time required")
    local = after.astimezone(LOCAL_ZONE)
    for offset in range(8):
        candidate = (local + timedelta(days=offset)).replace(
            hour=schedule.hour, minute=schedule.suggested_minute, second=0, microsecond=0)
        weekday = candidate.weekday() < 5
        eligible = (schedule.day_scope == "ALL_DAYS"
                    or schedule.day_scope == "WEEKDAYS" and weekday
                    or schedule.day_scope == "WEEKENDS" and not weekday)
        if eligible and candidate > local:
            return candidate.astimezone(UTC)
    raise ValueError("Invalid schedule")


class RecommenderService:
    """All SQL runs in workers, with no HTTP inside the shared transaction guard."""

    def __init__(self, automation: AutomationService) -> None:
        """Reuse the existing transaction and command admission infrastructure."""
        self.automation = automation
        self.commands = automation.commands

    def history(self) -> list[dict[str, Any]]:
        """Close the read transaction before the caller sends the HTTP request."""
        with self.commands.sessions() as session:
            self.commands._ready(session)
            return read_history(session, self.commands.clock.utcnow())

    def accept(self, response: RecommendResponse) -> None:
        """Validate the entire response before updating laws in ascending rank order."""
        if response.status != "READY":
            return

        def operation(session: Session, resources: AdmissionResources) -> None:
            """Commit identities, cooldown and scenario suggestions atomically."""
            self.commands._ready(session)
            for item in response.recommendations:
                self.automation.validate_recommendation(session, item)
            now = self.commands.clock.utcnow()
            count = session.scalar(select(func.count()).select_from(RecommendationRule))
            for item in sorted(response.recommendations, key=lambda r: r.rank):
                key = item.identity()
                rule = session.get(RecommendationRule, key)
                if rule is None:
                    count += 1
                    if count > MAX_RULES:
                        raise RecommendUnavailable("RECOMMENDER_RULE_CAPACITY")
                    rule = RecommendationRule(
                        rule_key=key, payload=item.model_dump_json(), rank=item.rank,
                        generation=0, last_seen_at=now, valid_until=now + timedelta(days=14),
                        next_due_at=next_occurrence(item.schedule, now) if item.schedule else None,
                    )
                    session.add(rule)
                else:
                    previous = Recommendation.model_validate_json(rule.payload)
                    if item.schedule and (previous.schedule != item.schedule or rule.valid_until <= now):
                        rule.next_due_at = next_occurrence(item.schedule, now)
                rule.payload, rule.rank = item.model_dump_json(), item.rank
                rule.last_seen_at, rule.valid_until = now, now + timedelta(days=14)
                if item.type == "ACTION_SCENARIO" and (
                        rule.cooldown_until is None or now >= rule.cooldown_until):
                    rule.generation += 1
                    self._suggest(session, resources, rule, item, f"{key}:{rule.generation}")
                    rule.cooldown_until = now + timedelta(
                        seconds=self.automation.settings(session)["suggestion_ttl_seconds"])
            session.flush()

        self.commands.commit(operation)

    def _suggest(self, session: Session, resources: AdmissionResources,
                 rule: RecommendationRule, item: Recommendation, trigger: str) -> None:
        """Create a frozen occurrence; the first action is only a legacy storage anchor."""
        action = item.actions[0]
        self.automation.suggest(session, resources, device_id=action.device_id,
                                intent=action.intent, source="RECOMMENDER", trigger=trigger,
                                recommendation=item)

    def tick(self) -> None:
        """Materialize due schedules once; never catch up missed executions after downtime."""
        # Avoid recovery/guard work each second when nothing can be due.
        now = self.commands.clock.utcnow()
        with self.commands.sessions() as session:
            self.commands._ready(session)
            due = session.scalar(select(RecommendationRule.rule_key).where(
                RecommendationRule.next_due_at <= now).limit(1))
        if due is None:
            return

        def operation(session: Session, resources: AdmissionResources) -> None:
            """Advance each cursor in the same transaction as its one occurrence."""
            now = self.commands.clock.utcnow()
            rules = session.scalars(select(RecommendationRule).where(
                RecommendationRule.next_due_at <= now).order_by(
                    RecommendationRule.rank, RecommendationRule.rule_key).limit(MAX_RULES)).all()
            if not rules:
                return without_mutation(None)
            for rule in rules:
                item = Recommendation.model_validate_json(rule.payload)
                due_at = rule.next_due_at
                local_date = due_at.astimezone(LOCAL_ZONE).date().isoformat()
                rule.next_due_at = (next_occurrence(item.schedule, now)
                                    if rule.valid_until > now else None)
                if (rule.valid_until <= now or (now - due_at).total_seconds() >= DUE_GRACE_SECONDS
                        or rule.last_occurrence_date == local_date):
                    continue
                self.automation.validate_recommendation(session, item)
                rule.last_occurrence_date = local_date
                self._suggest(session, resources, rule, item, f"{rule.rule_key}:{local_date}")
            session.flush()

        self.commands.commit(operation)
