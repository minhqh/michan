"""Safe Problem Details. Only public, constant messages cross the boundary."""
import logging
from http import HTTPStatus
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .db import DataIntegrityError, StorageUnavailable

CODES = {
    "INVALID_JSON": (400, "Invalid JSON syntax."),
    "NOT_FOUND": (404, "Resource not found."),
    "METHOD_NOT_ALLOWED": (405, "Method not allowed."),
    "VALIDATION_ERROR": (422, "Request validation failed."),
    "DATA_INTEGRITY_ERROR": (503, "Required persistent data is missing or invalid."),
    "STORAGE_UNAVAILABLE": (503, "Storage is unavailable."),
    "CONFIGURATION_ERROR": (503, "Configuration is invalid."),
    "INTERNAL_ERROR": (500, "An unexpected error occurred."),
}
ISSUE_CODES = {"required", "invalid_type", "invalid_value", "unknown_field"}
PUBLIC_FIELDS = {"body", "query", "path"}


class Problem(Exception):
    """A public error code with optional redacted field issues."""
    def __init__(self, code: str, *, errors: list[dict[str, str]] | None = None) -> None:
        """Accept only allowlisted error codes at the public error boundary."""
        if code not in CODES:
            raise ValueError("Unknown public problem code")
        super().__init__(code)
        self.code = code
        self.errors = errors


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

    headers = {"Cache-Control": "no-store"}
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
