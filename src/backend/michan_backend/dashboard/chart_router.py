"""Authenticated and rate-admitted chart read endpoint."""

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from michan_backend.identity.router import admit_request
from michan_backend.identity.security import token_digest

from .chart_schemas import CHART_KEYS, ChartResponse
from .responses import DashboardResponse
from .router import READ_RESPONSES, SENSOR_FILTER, TIME_SCHEMA, query_parameter
from .schemas import singleton_query

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


@router.get(
    "/sensor-history/chart", operation_id="readSensorHistoryChart",
    response_model=ChartResponse, responses=READ_RESPONSES,
    openapi_extra={"security": [{"BearerSession": []}], "parameters": [
        {**query_parameter("from", TIME_SCHEMA), "required": True},
        {**query_parameter("to", TIME_SCHEMA), "required": True},
        {**SENSOR_FILTER, "required": True},
        query_parameter("point_count", {"type": "integer", "enum": [11, 13, 15],
                                         "default": 13, "x-lexical-integer": True}),
    ]},
)
async def get_sensor_history_chart(request: Request) -> DashboardResponse:
    """Admit before validation, then render exact values with private no-store caching."""
    _, token = await admit_request(request, "readSensorHistoryChart", allowed_roles={"ADMIN", "HOME_USER"})
    pairs = request.query_params.multi_items()
    singleton_query(pairs, CHART_KEYS, body=await request.body())
    data = await run_in_threadpool(request.app.state.dashboard.chart, pairs, digest=token_digest(token))
    return DashboardResponse(data, headers={"Cache-Control": "no-store"})
