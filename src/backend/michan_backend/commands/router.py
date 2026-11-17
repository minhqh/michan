"""Human HTTP admission and owner/Admin command detail."""

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from michan_backend.common.errors import Problem, problem_responses
from michan_backend.dashboard.schemas import singleton_query
from michan_backend.identity.router import admit_request, read_body
from michan_backend.identity.security import token_digest

from .schemas import (
    CommandDTO,
    CommandList,
    CreateCommandRequest,
    canonical_uuid,
    command_problem_schema,
    history_parameters,
)

router = APIRouter(prefix="/api/v1", tags=["commands"])


@router.post(
    "/commands",
    operation_id="createCommand",
    status_code=202,
    response_model=CommandDTO,
    responses={
        **problem_responses(
            400, 401, 403, 404, 422, 429, 500, 503,
            command_capacity=True
        ),
        200: {"model": CommandDTO},
        409: {
            "description": "Command conflict",
            "content": {
                "application/problem+json": {"schema": command_problem_schema()}
            },
        },
    },
    openapi_extra={
        "security": [{"BearerSession": []}],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": CreateCommandRequest.model_json_schema()}
            },
        },
    },
)
async def create_command(request: Request) -> JSONResponse:
    """Admit a manual request, then return its idempotent command result and HTTP status."""
    _, token = await admit_request(
        request,
        "createCommand",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    singleton_query(request.query_params.multi_items(), set())
    body = await read_body(request, CreateCommandRequest)
    result, status = await run_in_threadpool(
        request.app.state.commands.create,
        body.model_dump(),
        digest=token_digest(token)
    )

    return JSONResponse(
        result,
        status_code=status,
        headers={"Cache-Control": "no-store"}
    )


@router.get(
    "/commands/{cmd_id}",
    operation_id="getCommand",
    response_model=CommandDTO,
    responses=problem_responses(401, 403, 404, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [
            {
                "name": "cmd_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
    },
)
async def get_command(request: Request) -> JSONResponse:
    """Validate a command UUID and return an authorized owner/Admin projection."""
    _, token = await admit_request(
        request,
        "getCommand",
        allowed_roles={"ADMIN", "HOME_USER"}
    )

    singleton_query(
        request.query_params.multi_items(),
        set(),
        body=await request.body()
    )
    try:
        cmd_id = canonical_uuid(request.path_params["cmd_id"])
    except ValueError:
        raise Problem(
            "VALIDATION_ERROR",
            errors=[{"field": "cmd_id", "code": "invalid_value"}]
        ) from None

    result = await run_in_threadpool(
        request.app.state.commands.get,
        cmd_id,
        digest=token_digest(token)
    )

    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get(
    "/command-logs",
    operation_id="listCommandLogs",
    response_model=CommandList,
    responses=problem_responses(401, 403, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": history_parameters(),
    },
)
async def get_history(request: Request) -> JSONResponse:
    """Require Admin admission before querying bounded command history."""
    _, token = await admit_request(request, "listCommandLogs", allowed_roles={"ADMIN"})

    result = await run_in_threadpool(
        request.app.state.commands.history,
        request.query_params.multi_items(),
        digest=token_digest(token),
        body=await request.body(),
    )

    return JSONResponse(result, headers={"Cache-Control": "no-store"})
