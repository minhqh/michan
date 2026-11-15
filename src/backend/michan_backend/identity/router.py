"""HTTP adapters: admission before authentication errors and body validation."""
import json
from typing import Never

from fastapi import APIRouter, Request
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from michan_backend.common.errors import Problem, problem_responses

from .schemas import (
    LoginRequest,
    LoginResponse,
    UserResponse,
)
from .service import Principal

router = APIRouter(prefix="/api/v1/auth", tags=["identity"])
bearer_scheme = HTTPBearer(auto_error=False)
NO_STORE = {"Cache-Control": {
    "schema": {
        "type": "string",
        "const": "no-store"
    }
}}


async def admit_request(
    request: Request,
    operation: str
) -> tuple[Principal | None, str | None]:
    """Charge applicable IP and authenticated-user budgets before input checks."""
    control = request.app.state.abuse_control
    if control is None:
        raise Problem("ABUSE_CONTROL_UNAVAILABLE")

    ip = request.client.host if request.client else "unknown-peer"
    control.precheck(ip, operation)

    principal, token, auth_error = None, None, None
    if operation != "login":
        credentials = await bearer_scheme(request)
        if (
            credentials and credentials.credentials
            and not any(c.isspace() for c in credentials.credentials)
        ):
            token = credentials.credentials
        try:
            principal = await run_in_threadpool(
                request.app.state.identity.authenticate,
                token
            )
        except Exception as error:  # noqa: BLE001 - Debit the IP quota before re-raising the authentication error.
            # Even a rejected auth request must finish IP-only admission.
            auth_error = error

    control.admit(ip, operation, user_id=principal.user_id if principal else None)
    if auth_error is not None:
        raise auth_error

    return principal, token


async def read_body[T: BaseModel](request: Request, schema: type[T]) -> T:
    """Parse strict JSON after admission and validate the requested Pydantic model."""
    def invalid_constant(value: str) -> Never:
        """Reject nonstandard JSON numbers such as NaN and Infinity."""
        raise ValueError

    try:
        body = await request.body()
        if not body:
            raise Problem("VALIDATION_ERROR", errors=[
                {"field": "body", "code": "required"}
            ])

        payload = json.loads(body.decode("utf-8"), parse_constant=invalid_constant)
    except (UnicodeDecodeError, ValueError):
        raise Problem("INVALID_JSON") from None

    try:
        return schema.model_validate(payload)
    except ValidationError as error:
        issues = []
        for item in error.errors(
            include_input=False,
            include_context=False,
            include_url=False):
            kind = item["type"]
            issues.append({
                "field": str(item["loc"][-1]) if item["loc"] else "body",
                "code": "required" if kind == "missing" else
                        "unknown_field" if kind == "extra_forbidden" else
                        "invalid_value",
            })

        raise Problem("VALIDATION_ERROR", errors=issues) from None


@router.post(
    "/login",
    response_model=LoginResponse,
    operation_id="login",
    responses={
        **problem_responses(400, 401, 422, 429, 500, 503),
        200: {"headers": NO_STORE}
    },
    openapi_extra={
        "security": [], "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": LoginRequest.model_json_schema()}
            }
        }
    }
)
async def login(request: Request) -> JSONResponse:
    """Authenticate submitted credentials and return a non-cacheable bearer token."""
    await admit_request(request, "login")

    payload = await read_body(request, LoginRequest)
    result = await run_in_threadpool(
        request.app.state.identity.login,
        payload.username,
        payload.password.get_secret_value()
    )
    response = LoginResponse(
        access_token=result.access_token,
        expires_at=result.expires_at,
        user=result.user
    )

    return JSONResponse(
        response.model_dump(mode="json"),
        headers={"Cache-Control": "no-store"}
    )


@router.get(
    "/me",
    response_model=UserResponse,
    operation_id="getCurrentUser",
    responses={**problem_responses(401, 429, 500, 503), 200: {"headers": NO_STORE}},
    openapi_extra={
        "security": [{"BearerSession": []}]
    }
)
async def me(request: Request) -> JSONResponse:
    """Return the authenticated account after request-budget admission."""
    principal, _token = await admit_request(request, "getCurrentUser")
    response = UserResponse(**principal.public_user())
    return JSONResponse(
        response.model_dump(mode="json"),
        headers={"Cache-Control": "no-store"}
    )


@router.post(
    "/logout",
    status_code=204,
    operation_id="logout",
    responses={**problem_responses(401, 429, 500, 503), 204: {"headers": NO_STORE}},
    openapi_extra={
        "security": [{"BearerSession": []}]
    }
)
async def logout(request: Request) -> Response:
    """Revoke the admitted bearer session and return an empty no-store response."""
    _principal, token = await admit_request(request, "logout")
    await run_in_threadpool(request.app.state.identity.logout, token)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
