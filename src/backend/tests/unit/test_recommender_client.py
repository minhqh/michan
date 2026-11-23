import asyncio
import copy
import json

import httpx
import pytest
from pydantic import ValidationError

from michan_backend.common.config import Settings
from michan_backend.recommender.client import RecommendClient, RecommendUnavailable
from michan_backend.recommender.contract import RecommendResponse
from tests.recommender_support import item, ready, response


def settings(**changes):
    return Settings(_env_file=None, database_url="sqlite+pysqlite:///unused.db",
                    gateway_id="test-gateway", cors_origins=[],
                    recommend_url="http://127.0.0.1:9000/recommend", **changes)


def mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(
        **kwargs, transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("status", ["COLD_START", "INSUFFICIENT_DATA", "NO_PATTERNS", "EMPTY"])
def test_empty_lifecycle(status):
    assert RecommendResponse.model_validate(response(status=status)).total == 0
    with pytest.raises(ValidationError):
        RecommendResponse.model_validate(response(item(), status=status))


@pytest.mark.parametrize("change", [
    {"total": 2}, {"has_recommendations": False}, {"status": "EMPTY"},
    {"status": "MAYBE"}, {"auto_execute": True}, {"schema_scope": "v2"},
    {"metadata": {"valid_command_count": 0}}, {"metadata": {"valid_command_count": True}},
])
def test_top_level_contradictions(change):
    with pytest.raises(ValidationError):
        RecommendResponse.model_validate(response(item()) | change)


@pytest.mark.parametrize("change", [
    {"score": float("nan")}, {"score": float("inf")}, {"score": True},
    {"requires_confirmation": "false"}, {"rank": 2}, {"device_id": None},
    {"actions": []}, {"schedule": None}, {"intent": "UNKNOWN"},
    {"schedule": {"hour": 7, "suggested_minute": 15, "suggested_time": "08:15", "day_scope": "ALL_DAYS"}},
])
def test_bad_items(change):
    with pytest.raises(ValidationError):
        ready(item(**change))


def test_group_shape_rank_sort_and_identity():
    scenario = item("ACTION_SCENARIO")
    parsed = ready(scenario).recommendations[0]
    assert parsed.device_id is None and len(parsed.actions) == 2
    reordered = copy.deepcopy(scenario)
    reordered["actions"].reverse()
    reordered["recommendation_id"] = "changed-ai-id"
    assert ready(reordered).recommendations[0].identity() == parsed.identity()
    for change in ({"device_id": "fan-01"}, {"actions": scenario["actions"] * 2}):
        with pytest.raises(ValidationError):
            ready(scenario | change)
    first = item(rank=1)
    second = item("ACTION_SCENARIO", rank=2, recommendation_id="group")
    assert ready(second, first).recommendations[0].rank == 2


def test_request_contract_and_auth(monkeypatch):
    def handler(request):
        assert request.method == "POST"
        assert request.headers["authorization"] == "Bearer ephemeral-test-key"
        assert json.loads(request.content) == {"command_history": [], "observation_days": 14,
                                               "max_recommendations": 10}
        return httpx.Response(200, json=response(item("ACTION_SCENARIO")))
    mock_http(monkeypatch, handler)
    result = asyncio.run(RecommendClient(settings(ai_credential="ephemeral-test-key")).recommend([]))
    assert len(result.recommendations[0].actions) == 2


@pytest.mark.parametrize("code,body", [
    (401, b"secret"), (403, b""), (500, b""), (302, b""), (200, b"not-json"),
    (200, b"{}"), (200, b"x" * 131073),
    (200, b'{"status":"EMPTY","status":"READY"}'),
    (200, b'{"metadata":{"bad":NaN}}'),
])
def test_controlled_errors(monkeypatch, code, body):
    mock_http(monkeypatch, lambda request: httpx.Response(code, content=body))
    with pytest.raises(RecommendUnavailable, match="^RECOMMENDER_UNAVAILABLE$"):
        asyncio.run(RecommendClient(settings()).recommend([]))


def test_total_timeout_and_network(monkeypatch):
    async def slow(request):
        await asyncio.sleep(.1)
        return httpx.Response(200, json=response())
    mock_http(monkeypatch, slow)
    with pytest.raises(RecommendUnavailable):
        asyncio.run(RecommendClient(settings(recommend_timeout_seconds=.01)).recommend([]))

    def disconnected(request):
        raise httpx.ConnectError("private transport details", request=request)

    mock_http(monkeypatch, disconnected)
    with pytest.raises(RecommendUnavailable, match="^RECOMMENDER_UNAVAILABLE$"):
        asyncio.run(RecommendClient(settings()).recommend([]))


def test_request_bound_does_not_send(monkeypatch):
    mock_http(monkeypatch, lambda request: pytest.fail("Oversized history was sent"))
    with pytest.raises(RecommendUnavailable, match="HISTORY_TOO_LARGE"):
        asyncio.run(RecommendClient(settings()).recommend([{"intent": "x" * 2100000}]))


def test_optional_configuration_and_deadlines():
    assert settings().recommend_timeout_seconds == 5
    assert settings().nlp_timeout_seconds == 2
    for seconds in (2.1, float("inf"), float("nan")):
        with pytest.raises(ValidationError):
            settings(nlp_timeout_seconds=seconds)
