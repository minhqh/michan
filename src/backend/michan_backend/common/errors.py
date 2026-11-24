"""Safe Problem Details. Only public, constant messages cross the boundary."""
import logging
from http import HTTPStatus
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .db import DataIntegrityError, StorageUnavailable

CODES = {
    "VOICE_IN_PROGRESS": (409, "This voice request is already being processed."),
    "VOICE_INTERRUPTED": (409, "This voice request was interrupted; it will not be replayed."),
    "VOICE_UNKNOWN": (422, "The intent is unknown."),
    "VOICE_LOW_CONFIDENCE": (422, "Recognition confidence is too low."),
    "VOICE_UNRECOGNIZED": (422, "No unique fallback command matched."),
    "VOICE_DEVICE_AMBIGUOUS": (422, "The target device cannot be identified uniquely."),
    "SUGGESTION_NOT_FOUND": (404, "Suggestion not found."),
    "SUGGESTION_EXPIRED": (409, "Suggestion has expired."),
    "SUGGESTION_DECISION_CONFLICT": (409, "Suggestion already has a different decision."),
    "DEVICE_NOT_FOUND": (404, "Device not found."),
    "COMMAND_NOT_FOUND": (404, "Command not found."),
    "COMMAND_CAPACITY_UNAVAILABLE": (503, "Command admission capacity is unavailable."),
    "REQUEST_ID_CONFLICT": (409, "Request identity already has different content."),
    "GATEWAY_OFFLINE": (409, "Gateway is offline."),
    "GATEWAY_UNAVAILABLE": (409, "Gateway is not ready for this command."),
    "DEVICE_BUSY": (409, "Device has a pending command."),
    "DEVICE_RESULT_UNRESOLVED": (409, "Device has an unresolved command."),
    "PRIORITY_BLOCKED": (409, "A higher priority action prevents execution."),
    "COMMAND_NOT_DISPATCHED": (409, "Command was not dispatched."),
    "COMMAND_EXPIRED": (409, "Command execution deadline expired."),
    "STORAGE_FULL": (409, "Gateway ledger cannot admit this command."),
    "CLOCK_UNTRUSTED": (409, "Execution clock is not trusted."),
    "INVALID_JSON": (400, "Invalid JSON syntax."),
    "SESSION_INVALID": (401, "Session is missing or invalid."),
    "INVALID_CREDENTIALS": (401, "Invalid credentials."),
    "FORBIDDEN": (403, "This operation is not permitted."),
    "USER_NOT_FOUND": (404, "User not found."),
    "NOT_FOUND": (404, "Resource not found."),
    "METHOD_NOT_ALLOWED": (405, "Method not allowed."),
    "USERNAME_CONFLICT": (409, "Username is already in use."),
    "LAST_ADMIN_CONFLICT": (409, "At least one Admin must remain."),
    "SETTINGS_VERSION_CONFLICT": (409, "Settings version has changed."),
    "VALIDATION_ERROR": (422, "Request validation failed."),
    "RATE_LIMITED": (429, "Request budget exceeded; retry after the indicated delay."),
    "ABUSE_CONTROL_UNAVAILABLE": (503, "Request admission is unavailable."),
    "DATA_INTEGRITY_ERROR": (503, "Required persistent data is missing or invalid."),
    "SETUP_REQUIRED": (503, "Initial setup is required."),
    "STORAGE_UNAVAILABLE": (503, "Storage is unavailable."),
    "CONFIGURATION_ERROR": (503, "Configuration is invalid."),
    "INTERNAL_ERROR": (500, "An unexpected error occurred."),
}
ISSUE_CODES = {
    "required",
    "invalid_type",
    "out_of_range",
    "invalid_precision",
    "invalid_value",
    "unknown_field",
    "empty_patch"
}
PUBLIC_FIELDS = {
    "text",
    "decision",
    "suggestion_id",
    "client_request_id",
    "device_id",
    "requested_state",
    "cmd_id",
    "status",
    "gateway_id",
    "sensor_id",
    "from",
    "to",
    "page_size",
    "order",
    "point_count",
    "continuation",
    "body",
    "query",
    "path",
    "username",
    "password",
    "role",
    "user_id",
    "limit",
    "offset",
    "expected_version",
    "automation_mode",
    "temperature_threshold",
    "away_mode",
    "confirm_override_enabled",
    "max_sensor_age_seconds",
    "suggestion_ttl_seconds",
}


class Problem(Exception):
    """A public error code with optional redacted field issues and retry delay."""
    def __init__(self, code: str, *, retry_after: int | None = None, errors: list[dict[str, str]] | None = None) -> None:
        """Validate the public error code and mandatory rate-limit retry delay."""
        if code not in CODES:
            raise ValueError("Unknown public problem code")

        if code == "RATE_LIMITED" and (type(retry_after) is not int or retry_after < 1):
            raise ValueError("RATE_LIMITED requires positive integer Retry-After")

        super().__init__(code)
        self.code = code
        self.retry_after = retry_after
        self.errors = errors


class CommandProblem(Problem):
    """Only command-specific conflicts expose a nullable command identity."""
    def __init__(self, code: str, cmd_id: str | None = None) -> None:
        """Restrict command-identity exposure to the allowlisted command conflicts."""
        if code not in {
            "REQUEST_ID_CONFLICT",
            "GATEWAY_OFFLINE",
            "GATEWAY_UNAVAILABLE",
            "DEVICE_BUSY",
            "DEVICE_RESULT_UNRESOLVED",
            "PRIORITY_BLOCKED",
            "COMMAND_NOT_DISPATCHED",
            "COMMAND_EXPIRED",
            "STORAGE_FULL",
            "CLOCK_UNTRUSTED"
        }:
            raise ValueError("Invalid command conflict")

        super().__init__(code)
        self.cmd_id = cmd_id


def problem_response(request: Request, error: Problem) -> JSONResponse:
    """Render an allowlisted problem document and required security headers."""
    status, detail = CODES[error.code]
    body = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "code": error.code,
        "request_id": getattr(request.state, "request_id", str(uuid4())),
    }
    if error.errors is not None:
        body["errors"] = [{
            "field": item["field"] if item["field"] in PUBLIC_FIELDS else "body",
            "code": item["code"] if item["code"] in ISSUE_CODES else "invalid_value",
        } for item in error.errors]

    if isinstance(error, CommandProblem):
        body["cmd_id"] = error.cmd_id

    headers = {"Cache-Control": "no-store"}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"

    if status == 429:
        headers.update({"Retry-After": str(error.retry_after), "Cache-Control": "no-store"})

    return JSONResponse(
        body,
        status_code=status,
        headers=headers,
        media_type="application/problem+json"
    )


def install_error_handlers(app: FastAPI) -> None:
    """Map framework and persistence failures to the same redacted wire format."""
    @app.exception_handler(Problem)
    async def handle_problem(request: Request, error: Problem) -> JSONResponse:
        """Render an intentional domain failure without leaking exception details."""
        return problem_response(request, error)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, error: RequestValidationError) -> JSONResponse:
        # Last-resort framework handler, not the product's pre-admission parser.
        """Reduce framework validation errors to public field and issue codes."""
        items = error.errors()
        if any(item["type"] == "json_invalid" for item in items):
            return problem_response(request, Problem("INVALID_JSON"))

        issues = []
        for item in items:
            kind = item["type"]
            code = ("required" if kind == "missing" else
                "unknown_field" if kind == "extra_forbidden" else
                "invalid_type" if kind.endswith(("_type", "_parsing")) else "invalid_value")
            field = str(item["loc"][-1]) if item["loc"] else "body"
            issues.append({"field": field, "code": code})

        return problem_response(request, Problem("VALIDATION_ERROR", errors=issues))

    @app.exception_handler(HTTPException)
    async def handle_http(request: Request, error: HTTPException) -> JSONResponse:
        """Translate framework HTTP failures into stable backend problem codes."""
        code = {
            400: "INVALID_JSON",
            401: "SESSION_INVALID",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            422: "VALIDATION_ERROR"
        }.get(
            error.status_code,
            "INTERNAL_ERROR"
        )
        return problem_response(request, Problem(code))

    @app.exception_handler(StorageUnavailable)
    @app.exception_handler(DBAPIError)
    async def handle_storage(request: Request, error: StorageUnavailable | DBAPIError) -> JSONResponse:
        """Hide database-driver details behind STORAGE_UNAVAILABLE."""
        return problem_response(request, Problem("STORAGE_UNAVAILABLE"))

    @app.exception_handler(DataIntegrityError)
    async def handle_integrity(request: Request, error: DataIntegrityError) -> JSONResponse:
        """Report invalid persistent state without serializing the affected rows."""
        return problem_response(request, Problem("DATA_INTEGRITY_ERROR"))

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, error: Exception) -> JSONResponse:
        # Never pass exception text/trace/input/URL to logging.
        """Log only a request ID and emit a generic internal-error response."""
        logging.getLogger("michan_backend").error(
            "request_failed code=INTERNAL_ERROR request_id=%s",
            request.state.request_id,
        )
        return problem_response(request, Problem("INTERNAL_ERROR"))


def problem_responses(*statuses: int, command_capacity: bool = False) -> dict[int, dict[str, Any]]:
    """OpenAPI documentation for the same redacted wire format used by handlers."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "title", "status", "detail", "instance", "code", "request_id"],
        "properties": {
            "type": {"type": "string", "const": "about:blank"},
            "title": {"type": "string"},
            "status": {"type": "integer", "minimum": 400, "maximum": 599},
            "detail": {"type": "string"},
            "instance": {"type": "string"},
            "code": {"type": "string"},
            "request_id": {"type": "string"},
            "errors": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["field", "code"],
                    "properties": {
                        "field": {"type": "string"},
                        "code": {"type": "string", "enum": sorted(ISSUE_CODES)}
                    },
                }
            },
        },
    }
    responses = {}
    for status in statuses:
        headers = {}
        if status == 401:
            headers["WWW-Authenticate"] = {"schema": {"type": "string", "const": "Bearer"}}

        if status == 429:
            headers = {
                "Retry-After": {"required": True, "schema": {"type": "integer", "minimum": 1}},
                "Cache-Control": {
                    "required": True,
                    "schema": {"type": "string", "const": "no-store"}
                },
            }

        response_schema = schema
        if status in {429, 503}:
            codes = sorted(
                code for code, (http_status, _) in CODES.items()
                if http_status == status and
                (command_capacity or code != "COMMAND_CAPACITY_UNAVAILABLE")
            )
            response_schema = {"allOf": [
                schema,
                {"properties": {
                    "status": {"const": status},
                    "code": {"const": codes[0]} if len(codes) == 1 else {"enum": codes},
                }}
            ]}

        responses[status] = {
            "description": HTTPStatus(status).phrase,
            "headers": headers,
            "content": {"application/problem+json": {"schema": response_schema}},
        }

    return responses
