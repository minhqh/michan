"""HTTP settings reads and exact-decimal partial updates after admission."""

import json
from decimal import Decimal, InvalidOperation
from typing import Never

from fastapi import APIRouter, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from michan_backend.common.errors import Problem, problem_responses
from michan_backend.identity.router import admit_request

from .schemas import SettingsPatch, SettingsResponse

router = APIRouter(prefix="/api/v1/system-settings", tags=["settings"])


async def read_patch(request: Request) -> SettingsPatch:
    """Parse settings JSON with exact decimals and validate the partial update."""
    def reject_constant(value: str) -> Never:
        """Reject non-finite constants before settings validation."""
        raise ValueError

    try:
        body = await request.body()
        if not body:
            raise Problem("VALIDATION_ERROR", errors=[{"field": "body", "code": "required"}])

        mapping = json.loads(
            body.decode("utf-8"),
            parse_float=Decimal,
            parse_int=int,
            parse_constant=reject_constant
        )
    except (ValueError, UnicodeDecodeError, InvalidOperation):
        raise Problem("INVALID_JSON") from None

    try:
        return SettingsPatch.model_validate(mapping)
    except ValidationError as error:
        issues = []
        for item in error.errors(include_input=False, include_context=False, include_url=False):
            kind = item["type"]
            issues.append({
                "field": str(item["loc"][-1]) if item["loc"] else "body",
                "code": "required" if kind == "missing" else
                        "unknown_field" if kind == "extra_forbidden" else
                        "invalid_value"
            })

        raise Problem("VALIDATION_ERROR", errors=issues) from None


@router.get(
    "",
    operation_id="readSystemSettings",
    response_model=SettingsResponse,
    responses=problem_responses(401, 429, 500, 503),
    openapi_extra={"security": [{"BearerSession": []}]}
)
async def get_settings(request: Request) -> JSONResponse:
    """Return validated settings after authenticated request admission."""
    _principal, token = await admit_request(request, "readSystemSettings")

    data = await run_in_threadpool(request.app.state.settings_service.read, token)

    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@router.patch(
    "",
    operation_id="patchSystemSettings",
    response_model=SettingsResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": SettingsPatch.model_json_schema()
                }
            }
        }
    }
)
async def patch_settings(request: Request) -> JSONResponse:
    """Require Admin admission before parsing and applying a versioned patch."""
    _principal, token = await admit_request(request, "patchSystemSettings", allowed_roles={"ADMIN"})

    body = await read_patch(request)
    data = await run_in_threadpool(request.app.state.settings_service.patch, token, body)

    return JSONResponse(data, headers={"Cache-Control": "no-store"})
