"""Authorized chart projection from exact representative measurement samples."""

from datetime import timedelta
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from michan_backend.common.db import DataIntegrityError
from michan_backend.common.errors import Problem

from . import repository
from .chart_repository import duration_microseconds, read_chart_rows
from .chart_schemas import ChartResponse, chart_query
from .domain import validate_quantity
from .responses import stamp
from .schemas import QueryPairs

if TYPE_CHECKING:
    from .service import DashboardService


def read_chart(service: DashboardService, pairs: QueryPairs, *, digest: str) -> dict[str, Any]:
    """Reauthorize, check catalog integrity and read one bounded chart snapshot."""
    with service.sessions() as session:
        service._authorize(session, digest)
        query = chart_query(pairs)
        _, catalog, _ = repository.readiness(session, service.settings.gateway_id)
        sensor = next((item for item in catalog["sensors"] if item["sensor_id"] == query["sensor_id"]), None)
        if sensor is None or sensor["type"] not in {"DHT11", "LDR"}:
            raise Problem("VALIDATION_ERROR", errors=[{"field": "sensor_id", "code": "invalid_value"}])
        rows = read_chart_rows(session, query, sensor)

    domains = {domain["quantity"]: domain for domain in sensor["quantities"]}
    selected = {}
    count = query["point_count"]
    for row in rows:
        key = row["quantity"], row["bucket_index"]
        if (key in selected or key[0] not in domains or not 0 <= key[1] < count
                or row["comparison_version"] != 1 or row["sample_count"] < 1):
            raise DataIntegrityError()
        selected[key] = (row, validate_quantity(row, domains[key[0]]))
    duration = duration_microseconds(query["from"], query["to"])
    series = []
    quantities = ("temperature", "humidity") if sensor["type"] == "DHT11" else ("light",)
    for quantity in quantities:
        points = []
        for index in range(count):
            # Nearest microsecond, ties to even; selection uses the unrounded center.
            center = query["from"] + timedelta(microseconds=round(Fraction((2 * index + 1) * duration, 2 * count)))
            point = {"bucket_at": stamp(center), "measured_at": None, "value": None,
                     "quality": "NO_DATA", "sample_count": 0}
            if (quantity, index) in selected:
                row, value = selected[quantity, index]
                point.update(measured_at=stamp(row["measured_at"]), value=value,
                             quality="VALID", sample_count=row["sample_count"])
            points.append(point)
        series.append({"sensor_id": sensor["sensor_id"], "sensor_type": sensor["type"],
                       "quantity": quantity, "unit": domains[quantity]["unit"], "points": points})
    result = {"query": {**query, "from": stamp(query["from"]), "to": stamp(query["to"])}, "series": series}
    ChartResponse.model_validate(result)
    return result
