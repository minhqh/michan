"""HTTP adapters: admission before authentication errors and body validation."""
import json
import re
from collections.abc import Set as AbstractSet
from typing import Never
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from michan_backend.common.errors import Problem, problem_responses

from .schemas import (
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    RoleChangeRequest,
    UserList,
    UserResponse,
)
from .service import Principal

router = APIRouter(prefix="/api/v1/auth", tags=["identity"])
users_router = APIRouter(prefix="/api/v1/users", tags=["identity"])
bearer_scheme = HTTPBearer(auto_error=False)
NO_STORE = {"Cache-Control": {
    "schema": {
        "type": "string",
        "const": "no-store"
    }
}}


async def admit_request(
    request: Request,
    operation: str, *,
    allowed_roles: AbstractSet[str] | None = None
) -> tuple[Principal | None, str | None]:
    """Charge applicable IP and authenticated-user budgets before role and input checks."""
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

    if (
        allowed_roles is not None
        and (
            principal is None
            or principal.role not in allowed_roles
        )
    ):
        raise Problem("FORBIDDEN")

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


@users_router.get(
    "",
    response_model=UserList,
    operation_id="listUsers",
    responses=problem_responses(401, 403, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20
                }
            },
            {
                "name": "offset",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0
                }
            },
        ]
    }
)
async def list_users(request: Request) -> JSONResponse:
    """Require Admin access before parsing pagination and listing accounts."""
    _principal, token = await admit_request(
        request, "listUsers",
        allowed_roles={"ADMIN"}
    )
    try:
        raw_limit = request.query_params.get("limit", "20")
        raw_offset = request.query_params.get("offset", "0")
        if not re.fullmatch(r"[0-9]+", raw_limit) or not re.fullmatch(r"[0-9]+", raw_offset):
            raise ValueError

        limit, offset = int(raw_limit), int(raw_offset)
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError
    except ValueError:
        raise Problem("VALIDATION_ERROR", errors=[
            {"field": "query", "code": "invalid_value"}
        ]) from None

    data = await run_in_threadpool(
        request.app.state.identity.list_users,
        token, limit, offset
    )
    response = UserList(**data)

    return JSONResponse(
        response.model_dump(mode="json"),
        headers={"Cache-Control": "no-store"}
    )


@users_router.post(
    "",
    status_code=201,
    response_model=UserResponse,
    operation_id="createUser",
    responses=problem_responses(400, 401, 403, 409, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": CreateUserRequest.model_json_schema()
                }
            }
        }
    }
)
async def create_user(request: Request) -> JSONResponse:
    """Require Admin access before validating and creating an account."""
    _principal, token = await admit_request(
        request, "createUser",
        allowed_roles={"ADMIN"}
    )
    body = await read_body(request, CreateUserRequest)
    data = await run_in_threadpool(
        request.app.state.identity.create_user,
        token, body.username,
        body.password.get_secret_value(),
        body.role
    )

    return JSONResponse(
        UserResponse(**data).model_dump(mode="json"),
        status_code=201,
        headers={"Cache-Control": "no-store"}
    )


@users_router.patch(
    "/{user_id}/role",
    response_model=UserResponse,
    operation_id="changeUserRole",
    responses=problem_responses(400, 401, 403, 404, 409, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": [{
            "name": "user_id",
            "in": "path",
            "required": True,
            "schema": {"type": "string", "format": "uuid"}
        }],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": RoleChangeRequest.model_json_schema()
                }
            }
        }
    }
)
async def change_role(request: Request) -> JSONResponse:
    """Validate the target UUID and requested role after Admin admission."""
    _principal, token = await admit_request(
        request, "changeUserRole",
        allowed_roles={"ADMIN"}
    )
    try:
        user_id = str(UUID(request.path_params["user_id"]))
    except ValueError:
        raise Problem("VALIDATION_ERROR", errors=[{"field": "user_id", "code": "invalid_value"}]) from None

    body = await read_body(request, RoleChangeRequest)
    data = await run_in_threadpool(
        request.app.state.identity.change_role,
        token,
        user_id,
        body.role
    )

    return JSONResponse(
        UserResponse(**data).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"}
    )
