"""Authenticated status-filtered alert listing endpoint."""

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from michan_backend.common.errors import problem_responses
from michan_backend.common.listing import page_parameters, page_query
from michan_backend.identity.router import admit_request
from michan_backend.identity.security import token_digest

from .schemas import STATUSES, AlertList

router = APIRouter(prefix="/api/v1", tags=["alerts"])


@router.get(
    "/alerts",
    operation_id="listAlerts",
    response_model=AlertList,
    responses=problem_responses(401, 403, 422, 429, 500, 503),
    openapi_extra={
        "security": [{"BearerSession": []}],
        "parameters": page_parameters(STATUSES),
    },
)
async def alerts(request: Request) -> JSONResponse:
    """Admit an authenticated read and return bounded alert and alarm-output projections."""
    _, token = await admit_request(
        request,
        "listAlerts",
        allowed_roles={"HOME_USER", "ADMIN"}
    )

    query = page_query(
        request.query_params.multi_items(),
        STATUSES,
        await request.body()
    )
    result = await run_in_threadpool(
        request.app.state.alerts.read,
        query,
        digest=token_digest(token)
    )

    return JSONResponse(result, headers={"Cache-Control": "no-store"})
