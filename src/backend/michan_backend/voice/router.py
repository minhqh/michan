"""Authenticated text-to-command and environment-query HTTP boundary."""

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from michan_backend.common.errors import Problem, problem_responses
from michan_backend.dashboard.responses import DashboardResponse
from michan_backend.dashboard.schemas import singleton_query
from michan_backend.identity.router import admit_request, read_body
from michan_backend.identity.security import token_digest

from .schemas import VoiceCommandResult, VoiceEnvironmentResult, VoiceInput

router = APIRouter(prefix="/api/v1", tags=["voice"])


@router.post(
    "/voice-commands",
    operation_id="createVoiceCommand",
    status_code=202,
    response_model=VoiceCommandResult,
    responses={
        **problem_responses(
            400, 401, 403, 409, 422, 429, 500, 503,
            command_capacity=True
        ),
        200: {"model": VoiceCommandResult | VoiceEnvironmentResult},
        409: {**problem_responses(409)[409], "model": VoiceCommandResult},
    },
    openapi_extra={
        "security": [{"BearerSession": []}],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": VoiceInput.model_json_schema()}},
        },
    },
)
async def voice(request: Request) -> DashboardResponse:
    """Admit and validate text input, then serialize the voice result with exact numbers."""
    _, token = await admit_request(
        request,
        "createVoiceCommand",
        allowed_roles={"HOME_USER", "ADMIN"}
    )

    singleton_query(request.query_params.multi_items(), set())
    body = await read_body(request, VoiceInput)
    result, status = await run_in_threadpool(
        request.app.state.voice.execute,
        body.model_dump(),
        digest=token_digest(token)
    )
    if "error_code" in result:
        raise Problem(result["error_code"])

    return DashboardResponse(
        result,
        status_code=status,
        headers={"Cache-Control": "no-store"}
    )
