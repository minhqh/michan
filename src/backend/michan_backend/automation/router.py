"""Authenticated suggestion listing and contextual confirmation endpoints."""

from typing import Literal, Self

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from michan_backend.commands.schemas import canonical_uuid
from michan_backend.common.errors import Problem, problem_responses
from michan_backend.common.listing import page_parameters, page_query
from michan_backend.dashboard.schemas import singleton_query
from michan_backend.identity.router import admit_request, read_body
from michan_backend.identity.security import token_digest
from michan_backend.voice.schemas import normalize

from .schemas import STATUSES, SuggestionDTO, SuggestionList


class DecisionInput(BaseModel):
    """Exactly one explicit decision or supported contextual confirmation phrase."""
    model_config = ConfigDict(
        extra="forbid", strict=True, hide_input_in_errors=True,
        # Publish the existing model validator's cross-field rule for API clients.
        # The unused format may be omitted or explicitly null, as before.
        json_schema_extra={"oneOf": [
            {"required": ["decision"], "properties": {
                "decision": {"enum": ["CONFIRM", "DECLINE"]}, "text": {"type": "null"},
            }},
            {"required": ["text"], "properties": {
                "text": {"type": "string"}, "decision": {"type": "null"},
            }},
        ]},
    )

    decision: Literal["CONFIRM", "DECLINE"] | None = None
    text: str | None = Field(default=None, min_length=1, max_length=4096)

    @model_validator(mode="after")
    def exclusive(self) -> Self:
        """Reject missing or simultaneous structured/text decision formats."""
        if (self.decision is None) == (self.text is None):
            raise ValueError("Exactly one decision format is required")

        return self

    def resolved(self) -> Literal["CONFIRM", "DECLINE"]:
        """Map a validated decision or supported Vietnamese phrase to CONFIRM/DECLINE."""
        if self.decision is not None:
            return self.decision

        value = normalize(self.text)
        # đồng ý / xác nhận
        if value in {"\u0111\u1ed3ng \u00fd", "x\u00e1c nh\u1eadn"}:
            return "CONFIRM"

        # không / không đồng ý / hủy
        if value in {"kh\u00f4ng", "kh\u00f4ng \u0111\u1ed3ng \u00fd", "h\u1ee7y"}:
            return "DECLINE"

        raise Problem("VALIDATION_ERROR")


router = APIRouter(prefix="/api/v1/suggestions", tags=["suggestions"])


@router.get(
    "",
    operation_id="listSuggestions",
    response_model=SuggestionList,
    responses=problem_responses(401, 403, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": page_parameters(STATUSES),
    },
)
async def suggestions(request: Request) -> JSONResponse:
    """Return an authenticated status-filtered suggestion page."""
    _, token = await admit_request(
        request,
        "listSuggestions",
        allowed_roles={"HOME_USER", "ADMIN"}
    )

    query = page_query(
        request.query_params.multi_items(),
        STATUSES,
        await request.body()
    )
    result = await run_in_threadpool(
        request.app.state.automation.read,
        query,
        digest=token_digest(token)
    )

    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post(
    "/{suggestion_id}/decision",
    operation_id="decideSuggestion",
    response_model=SuggestionDTO,
    responses=problem_responses(
        400, 401, 403, 404, 409, 422, 429, 500, 503,
        command_capacity=True
    ),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [
            {
                "name": "suggestion_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": DecisionInput.model_json_schema()}
            },
        },
    },
)
async def decision(request: Request) -> JSONResponse:
    """Validate the suggestion UUID and resolve the admitted user's decision."""
    _, token = await admit_request(
        request,
        "decideSuggestion",
        allowed_roles={"HOME_USER", "ADMIN"}
    )

    singleton_query(request.query_params.multi_items(), set())
    body = await read_body(request, DecisionInput)
    try:
        suggestion_id = canonical_uuid(request.path_params["suggestion_id"])
    except ValueError:
        raise Problem("VALIDATION_ERROR") from None

    result = await run_in_threadpool(
        request.app.state.automation.decide,
        suggestion_id,
        body.resolved(),
        digest=token_digest(token),
    )

    return JSONResponse(result, headers={"Cache-Control": "no-store"})
