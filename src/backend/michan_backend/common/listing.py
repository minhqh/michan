"""Shared status filtering and bounded pagination for alerts and suggestions."""

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from michan_backend.common.errors import Problem
from michan_backend.dashboard.schemas import QueryPairs, singleton_query

if TYPE_CHECKING:
    from michan_backend.alerts.models import Alert
    from michan_backend.automation.models import Suggestion


def page_parameters(statuses: Sequence[str]) -> list[dict[str, Any]]:
    """Describe the allowed status and bounded pagination fields for OpenAPI."""
    return [
        {
            "name": "status",
            "in": "query",
            "required": False,
            "schema": {"type": "string", "enum": statuses, "default": statuses[0]},
        },
        {
            "name": "limit",
            "in": "query",
            "required": False,
            "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        },
        {
            "name": "offset",
            "in": "query",
            "required": False,
            "schema": {
                "type": "integer",
                "minimum": 0,
                "maximum": 1000000,
                "default": 0,
            },
        },
    ]


def page_query(
    pairs: QueryPairs,
    statuses: Sequence[str],
    body: bytes = b""
) -> tuple[str, int, int]:
    """Reject duplicate, unknown or malformed query fields and return page bounds."""
    value = singleton_query(pairs, {"status", "limit", "offset"}, body=body)
    try:
        limit, offset = value.get("limit", "20"), value.get("offset", "0")
        if (
            not limit.isascii()
            or not limit.isdigit()
            or not offset.isascii()
            or not offset.isdigit()
        ):
            raise ValueError()

        limit, offset = int(limit), int(offset)
        if (
            not 1 <= limit <= 100
            or not 0 <= offset <= 1000000
            or value.get("status", statuses[0]) not in statuses
        ):
            raise ValueError()
    except ValueError, TypeError:
        raise Problem("VALIDATION_ERROR") from None

    return value.get("status", statuses[0]), limit, offset


def page[T: (Alert, Suggestion)](
    session: Session,
    model: type[T],
    status: str,
    limit: int,
    offset: int,
    key: InstrumentedAttribute[str],
    project: Callable[[T], dict[str, Any]]
) -> dict[str, Any]:
    """Project one status-filtered page within the caller's database session."""
    where = model.status == status
    # The shared write guard is used by callers where expiration is materialized.
    total = session.scalar(select(func.count()).select_from(model).where(where))
    rows = session.scalars(
        select(model)
        .where(where)
        .order_by(model.created_at.desc(), key.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return {
        "items": [project(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
