"""Authenticated dashboard reads."""

from typing import Any

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from michan_backend.common.errors import problem_responses
from michan_backend.identity.router import admit_request
from michan_backend.identity.security import token_digest

from .responses import DashboardResponse
from .schemas import (
    ID_PATTERN,
    TIMESTAMP_PATTERN,
    DevicesResponse,
    GatewaysResponse,
    LatestSensorsResponse,
    SensorLogsResponse,
    sensor_filters,
    singleton_query,
)

router = APIRouter(prefix="/api/v1", tags=["dashboard"])
READ_RESPONSES = {
    **problem_responses(401, 403, 422, 429, 500, 503),
    200: {
        "headers": {
            "Cache-Control": {"schema": {"type": "string", "const": "no-store"}}
        }
    },
}


def query_parameter(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    # Document the parameter without enabling FastAPI validation before admission.
    """Describe an optional query field using its independently defined schema."""
    return {"name": name, "in": "query", "required": False, "schema": schema}


TIME_SCHEMA = {"type": "string", "format": "date-time", "pattern": TIMESTAMP_PATTERN}
GATEWAY_FILTER = query_parameter(
    "gateway_id",
    {"type": "string", "minLength": 1, "maxLength": 64, "pattern": ID_PATTERN},
)
SENSOR_FILTER = query_parameter(
    "sensor_id",
    {
        "type": "string",
        "minLength": 1,
        "maxLength": 128,
        "pattern": ID_PATTERN
    },
)


@router.get(
    "/gateways",
    operation_id="listGateways",
    response_model=GatewaysResponse,
    responses=READ_RESPONSES,
    openapi_extra={"security": [{"BearerSession": []}]},
)
async def get_gateways(request: Request) -> DashboardResponse:
    """Admit and authenticate a catalog read before parsing its optional Gateway filter."""
    _, token = await admit_request(
        request,
        "listGateways",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    singleton_query(
        request.query_params.multi_items(),
        set(),
        body=await request.body()
    )
    data = await run_in_threadpool(
        request.app.state.dashboard.gateways,
        digest=token_digest(token)
    )

    return DashboardResponse(data, headers={"Cache-Control": "no-store"})


@router.get(
    "/devices",
    operation_id="listDevices",
    response_model=DevicesResponse,
    responses=READ_RESPONSES,
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [GATEWAY_FILTER],
    },
)
async def get_devices(request: Request) -> DashboardResponse:
    """Return authorized device projections after strict query validation."""
    _, token = await admit_request(
        request,
        "listDevices",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    query = sensor_filters(
        request.query_params.multi_items(),
        body=await request.body(),
        devices_only=True
    )
    data = await run_in_threadpool(
        request.app.state.dashboard.devices,
        digest=token_digest(token),
        **query
    )

    return DashboardResponse(data, headers={"Cache-Control": "no-store"})


@router.get(
    "/sensors/latest",
    operation_id="readLatestSensors",
    response_model=LatestSensorsResponse,
    responses=READ_RESPONSES,
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [GATEWAY_FILTER, SENSOR_FILTER],
    },
)
async def get_latest(request: Request) -> DashboardResponse:
    """Return current quantity values/errors evaluated against one freshness timestamp."""
    _, token = await admit_request(
        request,
        "readLatestSensors",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    filters = sensor_filters(
        request.query_params.multi_items(),
        body=await request.body()
    )
    data = await run_in_threadpool(
        request.app.state.dashboard.latest,
        digest=token_digest(token),
        **filters
    )

    return DashboardResponse(data, headers={"Cache-Control": "no-store"})


@router.get(
    "/sensor-logs",
    operation_id="listSensorLogs",
    response_model=SensorLogsResponse,
    responses=READ_RESPONSES,
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [
            GATEWAY_FILTER,
            SENSOR_FILTER,
            query_parameter("from", TIME_SCHEMA),
            query_parameter("to", TIME_SCHEMA),
            query_parameter("order", {"type": "string", "enum": ["asc", "desc"], "default": "asc"}),
            query_parameter(
                "page_size",
                {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 1000,
                    "default": 100,
                    "x-lexical-integer": True,
                },
            ),
            query_parameter(
                "continuation",
                {"type": "string", "minLength": 1, "maxLength": 8192}
            ),
        ],
    },
)
async def get_sensor_logs(request: Request) -> DashboardResponse:
    """Require authorized history access and validate snapshot-continuation filters."""
    _, token = await admit_request(
        request,
        "listSensorLogs",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    pairs = request.query_params.multi_items()
    # Body validation stays after admission, as do all query constraints.
    singleton_query(
        pairs,
        {"from", "to", "gateway_id", "sensor_id", "page_size", "order", "continuation"},
        body=await request.body(),
    )
    data = await run_in_threadpool(
        request.app.state.dashboard.history,
        pairs,
        digest=token_digest(token)
    )

    return DashboardResponse(data, headers={"Cache-Control": "no-store"})
