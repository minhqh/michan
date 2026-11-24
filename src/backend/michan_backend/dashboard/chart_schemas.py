"""Strict chart query and exact-number response contracts."""

import re
from datetime import timedelta
from typing import Any, Literal, Self

from pydantic import ConfigDict, Field, model_validator

from michan_backend.common.errors import Problem

from .canonical import identifier, timestamp
from .schemas import (
    DashboardDTO,
    EntityId,
    QueryPairs,
    WireNumber,
    WireTimestamp,
    singleton_query,
)

CHART_KEYS = {"from", "to", "sensor_id", "point_count"}


class ChartQuery(DashboardDTO):
    """Effective UTC interval, sensor and requested bucket count."""

    from_: WireTimestamp = Field(alias="from")
    to: WireTimestamp
    sensor_id: EntityId
    point_count: Literal[11, 13, 15]


class ChartPoint(DashboardDTO):
    """One real measurement or an explicit gap at an equal bucket's center."""

    model_config = ConfigDict(json_schema_extra={"allOf": [{
        "if": {"properties": {"quality": {"const": "VALID"}}},
        "then": {"properties": {"measured_at": {"type": "string"},
                                  "value": {"type": "number"}, "sample_count": {"minimum": 1}}},
        "else": {"properties": {"measured_at": {"type": "null"},
                                  "value": {"type": "null"}, "sample_count": {"const": 0}}},
    }]})

    bucket_at: WireTimestamp
    measured_at: WireTimestamp | None
    value: WireNumber | None
    quality: Literal["VALID", "NO_DATA"]
    sample_count: int = Field(ge=0)

    @model_validator(mode="after")
    def coherent_sample(self) -> Self:
        """Require real provenance and positive coverage exactly for valid points."""
        if self.quality == "VALID":
            if self.measured_at is None or self.value is None or self.sample_count < 1:
                raise ValueError("Valid chart points require a sample")
        elif self.measured_at is not None or self.value is not None or self.sample_count != 0:
            raise ValueError("Empty chart points cannot contain a sample")
        return self


class ChartSeries(DashboardDTO):
    """Supported sensor quantity with its original catalog unit."""

    model_config = ConfigDict(json_schema_extra={"allOf": [{
        "if": {"properties": {"quantity": {"const": quantity}}},
        "then": {"properties": {"sensor_type": {"const": kind}, "unit": {"const": unit}}},
    } for quantity, kind, unit in [("temperature", "DHT11", "Cel"),
                                   ("humidity", "DHT11", "%"), ("light", "LDR", "raw")]]})

    sensor_id: EntityId
    sensor_type: Literal["DHT11", "LDR"]
    quantity: Literal["temperature", "humidity", "light"]
    unit: Literal["Cel", "%", "raw"]
    points: list[ChartPoint] = Field(min_length=11, max_length=15)

    @model_validator(mode="after")
    def coherent_quantity(self) -> Self:
        """Keep each quantity paired with its physical sensor kind and unit."""
        expected = {
            "temperature": ("DHT11", "Cel"),
            "humidity": ("DHT11", "%"),
            "light": ("LDR", "raw"),
        }
        if (self.sensor_type, self.unit) != expected[self.quantity]:
            raise ValueError("Inconsistent chart quantity")
        return self


class ChartResponse(DashboardDTO):
    """Bounded, independent quantity series for one chart request."""

    model_config = ConfigDict(json_schema_extra={"allOf": [
        {"if": {"properties": {"query": {"properties": {"point_count": {"const": count}}}}},
         "then": {"properties": {"series": {"items": {"properties": {
             "points": {"minItems": count, "maxItems": count}}}}}}}
        for count in (11, 13, 15)
    ], "oneOf": [
        {"properties": {"series": {"minItems": 2, "maxItems": 2, "prefixItems": [
            {"properties": {"quantity": {"const": "temperature"}}},
            {"properties": {"quantity": {"const": "humidity"}}},
        ]}}},
        {"properties": {"series": {"minItems": 1, "maxItems": 1,
                                    "items": {"properties": {"quantity": {"const": "light"}}}}}},
    ]})

    query: ChartQuery
    series: list[ChartSeries] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def coherent_series(self) -> Self:
        """Require exactly the sensor's series and requested point count."""
        quantities = [series.quantity for series in self.series]
        if quantities not in (["temperature", "humidity"], ["light"]):
            raise ValueError("Incomplete chart series")
        for series in self.series:
            if series.sensor_id != self.query.sensor_id or len(series.points) != self.query.point_count:
                raise ValueError("Chart series does not match query")
        return self


def chart_query(pairs: QueryPairs, *, body: bytes = b"") -> dict[str, Any]:
    """Parse required history-compatible bounds and a strict lexical bucket count."""
    values = singleton_query(pairs, CHART_KEYS, body=body)
    for key in ("from", "to", "sensor_id"):
        if key not in values:
            raise Problem("VALIDATION_ERROR", errors=[{"field": key, "code": "required"}])
    fields = ["from"]
    try:
        start = timestamp(values["from"])
        fields = ["to"]
        end = timestamp(values["to"])
        fields = ["from", "to"]
        if not start < end or end - start > timedelta(days=7):
            raise ValueError
        fields = ["sensor_id"]
        identifier(values["sensor_id"], 128)
        fields = ["point_count"]
        count = values.get("point_count", "13")
        if not re.fullmatch(r"[0-9]+", count) or count.lstrip("0") not in {"11", "13", "15"}:
            raise ValueError
        return {"from": start, "to": end, "sensor_id": values["sensor_id"],
                "point_count": int(count.lstrip("0"))}
    except (ValueError, TypeError, OverflowError):
        raise Problem("VALIDATION_ERROR", errors=[
            {"field": field, "code": "invalid_value"} for field in fields
        ]) from None
