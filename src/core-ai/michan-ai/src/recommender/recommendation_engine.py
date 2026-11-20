from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

_INTENT_LABELS: dict[str, str] = {
    "TURN_ON_FAN": "bật quạt",
    "TURN_OFF_FAN": "tắt quạt",
    "TURN_ON_LIGHT": "bật đèn",
    "TURN_OFF_LIGHT": "tắt đèn",
    "OPEN_DOOR": "mở cửa",
    "CLOSE_DOOR": "đóng cửa",
}

_SCOPE_LABELS: dict[str, str] = {
    "ALL_DAYS": "hằng ngày",
    "WEEKDAYS": "các ngày trong tuần (Thứ 2 - Thứ 6)",
    "WEEKENDS": "cuối tuần (Thứ 7 - Chủ nhật)",
}

_OPPOSITE_INTENTS: dict[str, str] = {
    "TURN_ON_FAN": "TURN_OFF_FAN",
    "TURN_OFF_FAN": "TURN_ON_FAN",
    "TURN_ON_LIGHT": "TURN_OFF_LIGHT",
    "TURN_OFF_LIGHT": "TURN_ON_LIGHT",
    "OPEN_DOOR": "CLOSE_DOOR",
    "CLOSE_DOOR": "OPEN_DOOR",
}


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _parse_action_key(action_key: str) -> tuple[str, str]:
    device_id, sep, intent = str(action_key).rpartition(":")
    if not sep or not device_id.strip() or not intent.strip():
        raise ValueError(f"action_key không hợp lệ: '{action_key}'")
    return device_id.strip(), intent.strip()


def _is_door_action(actions: Sequence[Mapping[str, Any]]) -> bool:
    for act in actions:
        dev = str(act.get("device_id", "")).lower()
        intent = str(act.get("intent", "")).upper()
        if dev.startswith("door") or "DOOR" in intent:
            return True
    return False


@dataclass(slots=True)
class EngineConfig:
    min_commands: int = 10
    min_active_days: int = 1
    max_recommendations: int = 10
    time_weight: float = 0.6
    scenario_weight: float = 0.4
    conflict_score_margin: float = 0.05
    min_scenario_confidence: float = 0.6
    min_scenario_lift: float = 1.0


@dataclass(slots=True)
class IntermediateRecommendation:
    recommendation_id: str
    recommendation_type: str
    actions: list[dict[str, Any]]
    schedule: dict[str, Any] | None = None
    signal_sources: list[str] = field(default_factory=list)
    primary_metric_name: str = "pattern_score"
    primary_metric_value: float = 0.0
    support_count: int = 0
    signals: dict[str, Any] = field(default_factory=dict)
    reason_summary: str = ""
    requires_confirmation: bool = False

    @property
    def rec_id(self) -> str:
        return self.recommendation_id

    @property
    def rec_type(self) -> str:
        return self.recommendation_type

    @property
    def score(self) -> float:
        return self.primary_metric_value

    @property
    def score_metric(self) -> str:
        return self.primary_metric_name

    @property
    def reason(self) -> str:
        return self.reason_summary

    @property
    def device_id(self) -> str | None:
        if self.actions:
            return str(self.actions[0].get("device_id"))
        return None

    @property
    def intent(self) -> str | None:
        if self.actions:
            return str(self.actions[0].get("intent"))
        return None


@dataclass(slots=True)
class EngineResult:
    status: str
    status_reason: str | None = None
    recommendations: list[IntermediateRecommendation] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class RecommendationEngine:
    def __init__(
        self,
        config: EngineConfig | None = None,
        *,
        min_commands: int | None = None,
        max_recommendations: int | None = None,
        conflict_score_margin: float | None = None,
    ) -> None:
        self.config = config or EngineConfig()
        if min_commands is not None:
            self.config.min_commands = int(min_commands)
        if max_recommendations is not None:
            self.config.max_recommendations = int(max_recommendations)
        if conflict_score_margin is not None:
            self.config.conflict_score_margin = float(conflict_score_margin)

    @property
    def max_recommendations(self) -> int:
        return self.config.max_recommendations

    def _build_time_recommendations(
        self,
        time_patterns: Sequence[Any],
        has_frequency: bool,
    ) -> list[IntermediateRecommendation]:
        candidates: list[IntermediateRecommendation] = []
        sources = ["TIME_PATTERN", "FREQUENCY"] if has_frequency else ["TIME_PATTERN"]

        for pat in time_patterns:
            device_id = str(_get_field(pat, "device_id", "")).strip()
            intent = str(_get_field(pat, "intent", "")).strip()
            if not device_id or not intent:
                continue

            action_key = str(
                _get_field(pat, "action_key", f"{device_id}:{intent}")
            ).strip()
            hour = int(_get_field(pat, "hour", 0))
            suggested_minute = int(_get_field(pat, "suggested_minute", 0))
            suggested_time = str(
                _get_field(pat, "suggested_time", f"{hour:02d}:{suggested_minute:02d}")
            )
            day_scope = str(_get_field(pat, "day_scope", "ALL_DAYS")).upper()
            occurrences = int(_get_field(pat, "occurrences", 0))
            total_days = int(_get_field(pat, "total_days", 0))
            consistency = float(_get_field(pat, "consistency", 0.0))
            pattern_score = float(_get_field(pat, "pattern_score", consistency))

            score = round(min(1.0, max(0.0, pattern_score)), 4)
            intent_label = _INTENT_LABELS.get(intent, intent)
            scope_label = _SCOPE_LABELS.get(day_scope, day_scope)
            reason_summary = (
                f"Bạn thường {intent_label} ({device_id}) {scope_label} "
                f"vào khoảng {suggested_time} ({occurrences}/{total_days} ngày, "
                f"độ ổn định {consistency * 100:.0f}%)."
            )

            actions = [
                {
                    "device_id": device_id,
                    "intent": intent,
                    "action_key": action_key,
                }
            ]
            schedule = {
                "hour": hour,
                "suggested_minute": suggested_minute,
                "suggested_time": suggested_time,
                "day_scope": day_scope,
            }
            rec_id = f"time:{device_id}:{intent}:{hour}:{day_scope}"

            candidates.append(
                IntermediateRecommendation(
                    recommendation_id=rec_id,
                    recommendation_type="TIME_AUTOMATION",
                    actions=actions,
                    schedule=schedule,
                    signal_sources=list(sources),
                    primary_metric_name="pattern_score",
                    primary_metric_value=score,
                    support_count=occurrences,
                    signals={
                        "hour": hour,
                        "suggested_minute": suggested_minute,
                        "day_scope": day_scope,
                        "occurrences": occurrences,
                        "total_days": total_days,
                        "consistency": round(consistency, 4),
                        "pattern_score": score,
                    },
                    reason_summary=reason_summary,
                    requires_confirmation=_is_door_action(actions),
                )
            )

        return self._resolve_time_conflicts(candidates)

    def _resolve_time_conflicts(
        self,
        candidates: list[IntermediateRecommendation],
    ) -> list[IntermediateRecommendation]:
        if len(candidates) <= 1:
            return candidates

        ordered = sorted(
            candidates,
            key=lambda r: (-r.primary_metric_value, -r.support_count, r.recommendation_id),
        )
        dropped_indices: set[int] = set()

        for i in range(len(ordered)):
            if i in dropped_indices:
                continue
            rec_a = ordered[i]
            dev_a = rec_a.device_id
            intent_a = rec_a.intent or ""
            opposite_a = _OPPOSITE_INTENTS.get(intent_a)
            if not dev_a or not opposite_a or not rec_a.schedule:
                continue

            hour_a = rec_a.schedule.get("hour")
            scope_a = rec_a.schedule.get("day_scope", "ALL_DAYS")

            for j in range(i + 1, len(ordered)):
                if j in dropped_indices:
                    continue
                rec_b = ordered[j]
                if not rec_b.schedule:
                    continue
                if rec_b.device_id != dev_a:
                    continue
                if rec_b.intent != opposite_a:
                    continue
                if rec_b.schedule.get("hour") != hour_a:
                    continue

                scope_b = rec_b.schedule.get("day_scope", "ALL_DAYS")
                scopes_overlap = (
                    scope_a == scope_b or "ALL_DAYS" in {scope_a, scope_b}
                )
                if not scopes_overlap:
                    continue

                diff = abs(rec_a.primary_metric_value - rec_b.primary_metric_value)
                if diff < self.config.conflict_score_margin:
                    dropped_indices.add(i)
                    dropped_indices.add(j)
                    break
                else:
                    dropped_indices.add(j)

        return [
            rec for idx, rec in enumerate(ordered) if idx not in dropped_indices
        ]

    def _build_scenario_recommendations(
        self,
        association_rules: Sequence[Any],
    ) -> list[IntermediateRecommendation]:
        merged_by_pair: dict[tuple[str, ...], IntermediateRecommendation] = {}

        for rule in association_rules:
            raw_ant = _get_field(rule, "antecedents", [])
            if isinstance(raw_ant, str):
                ant_list = [raw_ant] if raw_ant.strip() else []
            else:
                ant_list = [str(x).strip() for x in (raw_ant or []) if str(x).strip()]

            raw_cons = _get_field(rule, "consequents", None)
            if raw_cons is None:
                single_cons = _get_field(rule, "consequent", None)
                cons_list = (
                    [str(single_cons).strip()]
                    if single_cons is not None and str(single_cons).strip()
                    else []
                )
            elif isinstance(raw_cons, str):
                cons_list = [raw_cons.strip()] if raw_cons.strip() else []
            else:
                cons_list = [str(x).strip() for x in raw_cons if str(x).strip()]

            all_keys = list(dict.fromkeys([*ant_list, *cons_list]))
            if len(all_keys) < 2:
                continue

            parsed_actions: list[tuple[str, str, str]] = []
            for ak in all_keys:
                dev_id, intent = _parse_action_key(ak)
                parsed_actions.append((dev_id, intent, f"{dev_id}:{intent}"))

            device_ids = [dev for dev, _, _ in parsed_actions]
            if len(set(device_ids)) < len(device_ids):
                continue

            support = float(_get_field(rule, "support", 0.0))
            confidence = float(_get_field(rule, "confidence", 0.0))
            lift = float(_get_field(rule, "lift", 0.0))
            support_count = int(_get_field(rule, "support_count", 0))

            if confidence < self.config.min_scenario_confidence:
                continue
            if lift < self.config.min_scenario_lift:
                continue

            sorted_parsed = sorted(parsed_actions, key=lambda item: item[2])
            pair_signature = tuple(item[2] for item in sorted_parsed)
            rec_id = f"scenario:{'+'.join(pair_signature)}"

            actions = [
                {
                    "device_id": dev_id,
                    "intent": intent,
                    "action_key": ak,
                }
                for dev_id, intent, ak in sorted_parsed
            ]
            action_phrases = [
                f"{_INTENT_LABELS.get(intent, intent)} ({dev_id})"
                for dev_id, intent, _ in sorted_parsed
            ]
            score = round(min(1.0, max(0.0, confidence)), 4)
            reason_summary = (
                f"Các thao tác {', '.join(action_phrases)} thường được thực hiện cùng nhau "
                f"(độ tin cậy {confidence * 100:.0f}%, lift {lift:.2f})."
            )

            candidate = IntermediateRecommendation(
                recommendation_id=rec_id,
                recommendation_type="ACTION_SCENARIO",
                actions=actions,
                schedule=None,
                signal_sources=["ASSOCIATION_RULE"],
                primary_metric_name="confidence",
                primary_metric_value=score,
                support_count=support_count,
                signals={
                    "support": round(support, 4),
                    "confidence": round(confidence, 4),
                    "lift": round(lift, 4),
                    "support_count": support_count,
                },
                reason_summary=reason_summary,
                requires_confirmation=_is_door_action(actions),
            )

            existing = merged_by_pair.get(pair_signature)
            if existing is None or (
                candidate.primary_metric_value,
                candidate.support_count,
            ) > (
                existing.primary_metric_value,
                existing.support_count,
            ):
                merged_by_pair[pair_signature] = candidate

        return list(merged_by_pair.values())

    @staticmethod
    def _extract_total_commands(freq_summary: Any) -> int:
        if freq_summary is None:
            return 0
        if isinstance(freq_summary, (int, float)) and not isinstance(freq_summary, bool):
            return int(freq_summary)

        containers = [freq_summary]
        nested_summary = _get_field(freq_summary, "summary", None)
        if nested_summary is not None:
            containers.append(nested_summary)

        explicit_keys = (
            "total_commands",
            "valid_command_count",
            "valid_commands",
            "total_valid_commands",
            "command_count",
            "total_records",
            "total_events",
            "total_rows",
            "valid_rows",
            "n_commands",
            "num_commands",
            "total_actions",
            "total_observations",
            "total_count",
            "valid_count",
            "succeeded_commands",
            "total",
            "count",
        )
        for container in containers:
            for key in explicit_keys:
                val = _get_field(container, key, None)
                if isinstance(val, (int, float)) and not isinstance(val, bool) and int(val) > 0:
                    return int(val)

            for map_key in ("device_counts", "action_counts", "intent_counts"):
                counts_map = _get_field(container, map_key, None)
                if isinstance(counts_map, Mapping) and counts_map:
                    total_mapped = sum(
                        int(v)
                        for v in counts_map.values()
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                    )
                    if total_mapped > 0:
                        return total_mapped

            for seq_key in ("action_stats", "action_frequencies", "items", "frequencies"):
                seq_val = _get_field(container, seq_key, None)
                if (
                    isinstance(seq_val, Sequence)
                    and not isinstance(seq_val, (str, bytes))
                    and seq_val
                ):
                    total_stats = sum(
                        int(
                            _get_field(item, "count", None)
                            or _get_field(item, "frequency", 0)
                            or 0
                        )
                        for item in seq_val
                    )
                    if total_stats > 0:
                        return total_stats

        return 0

    @staticmethod
    def _extract_active_days(freq_summary: Any) -> int:
        if freq_summary is None:
            return 0
        containers = [freq_summary]
        nested_summary = _get_field(freq_summary, "summary", None)
        if nested_summary is not None:
            containers.append(nested_summary)

        for container in containers:
            for key in ("total_days", "active_days", "observation_days", "days_count"):
                val = _get_field(container, key, None)
                if isinstance(val, (int, float)) and not isinstance(val, bool) and int(val) > 0:
                    return int(val)
        return 0

    def generate(
        self,
        freq_summary: Any,
        time_patterns: Sequence[Any] | None = None,
        association_rules: Sequence[Any] | None = None,
    ) -> EngineResult:
        total_commands = self._extract_total_commands(freq_summary)
        active_days = self._extract_active_days(freq_summary)

        metadata = {
            "valid_command_count": total_commands,
            "active_days": active_days,
            "max_recommendations": self.config.max_recommendations,
        }

        if total_commands <= 0:
            return EngineResult(
                status="COLD_START",
                status_reason="Chưa có lịch sử điều khiển hợp lệ để phân tích thói quen.",
                recommendations=[],
                metadata=metadata,
            )

        if total_commands < self.config.min_commands:
            return EngineResult(
                status="INSUFFICIENT_DATA",
                status_reason=(
                    f"Số lệnh hợp lệ ({total_commands}) chưa đạt ngưỡng tối thiểu "
                    f"({self.config.min_commands})."
                ),
                recommendations=[],
                metadata=metadata,
            )

        time_recs = self._build_time_recommendations(
            time_patterns or [],
            has_frequency=total_commands > 0,
        )
        scenario_recs = self._build_scenario_recommendations(
            association_rules or []
        )

        combined = [*time_recs, *scenario_recs]
        combined.sort(
            key=lambda r: (
                -r.primary_metric_value,
                -r.support_count,
                r.recommendation_id,
            )
        )
        final_recs = combined[: self.config.max_recommendations]

        if not final_recs:
            return EngineResult(
                status="NO_PATTERNS",
                status_reason="Chưa phát hiện quy luật lặp lại đủ độ tin cậy từ lịch sử điều khiển.",
                recommendations=[],
                metadata=metadata,
            )

        return EngineResult(
            status="READY",
            status_reason=None,
            recommendations=final_recs,
            metadata=metadata,
        )