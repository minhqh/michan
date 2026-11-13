"""Dashboard wire formatting; Decimal is rendered as an exact JSON number."""

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from starlette.responses import Response

from michan_backend.common.clock import utc_rfc3339

from .canonical import decimal_text


def stamp(value: datetime | None) -> str | None:
    return None if value is None else utc_rfc3339(value)


def numeric_json(value: Any) -> str:
    """Small dashboard-only renderer. Decimal stays an exact JSON number."""
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        return (
            "{"
            + ",".join(
                json.dumps(key, ensure_ascii=True) + ":" + numeric_json(item)
                for key, item in value.items()
            )
            + "}"
        )
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(numeric_json(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class DashboardResponse(Response):
    media_type = "application/json"

    def render(self, content: Any) -> bytes:
        return numeric_json(content).encode("utf-8")
