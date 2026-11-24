"""Bounded chart selection and sample counts in one SQL statement snapshot."""

from datetime import datetime
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import TextualSelect

from michan_backend.common.db import UTCDateTime

from .schemas import StorageRow


def duration_microseconds(start: datetime, end: datetime) -> int:
    """Compute exact integer duration without floating-point timestamp arithmetic."""
    delta = end - start
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def chart_statement(dialect: str) -> TextualSelect:
    """Rank valid measurements and count coverage in the same database snapshot.

    Integer rational distances preserve exact bucket boundaries and ties, even
    when a bucket center falls between microseconds. SQLite's legacy timestamp
    encodings are normalized in SQL without floating-point date functions.
    """
    if dialect == "postgresql":
        instant = "e.measured_at"
        delta = "CAST(EXTRACT(EPOCH FROM (e.measured_at - CAST(:from AS timestamp))) * 1000000 AS bigint)"
    elif dialect == "sqlite":
        instant = "(replace(substr(e.measured_at,1,19),'T',' ') || '.' || substr(substr(e.measured_at,21) || '000000',1,6))"
        delta = f"((CAST(strftime('%s',substr({instant},1,19)) AS INTEGER) - CAST(strftime('%s',substr(:from,1,19)) AS INTEGER))*1000000 + CAST(substr({instant},21,6) AS INTEGER) - CAST(substr(:from,21,6) AS INTEGER))"
    else:
        raise ValueError("Unsupported chart database dialect")
    statement = text(f"""
        /* sensor_history_chart */
        WITH samples AS (
            SELECT e.gateway_id, e.event_id, e.measured_at, e.comparison_version,
                   q.quantity, q.value_text, q.quality, q.reason, {delta} AS delta_us
            FROM sensor_events e
            JOIN sensor_event_quantities q
              ON q.gateway_id = e.gateway_id AND q.event_id = e.event_id
            WHERE e.sensor_id = :sensor_id AND e.gateway_id = :gateway_id
              AND {instant} >= :from AND {instant} < :to
              AND q.quality = 'VALID' AND q.quantity IN :quantities
        ), bucketed AS (
            SELECT *, CAST((delta_us * :point_count) / :duration_us AS bigint) AS bucket_index
            FROM samples
        ), ranked AS (
            SELECT *, COUNT(*) OVER (PARTITION BY quantity, bucket_index) AS sample_count,
                ROW_NUMBER() OVER (
                    PARTITION BY quantity, bucket_index
                    ORDER BY ABS(2 * :point_count * delta_us - (2 * bucket_index + 1) * :duration_us),
                             delta_us, gateway_id, event_id
                ) AS candidate_rank
            FROM bucketed
        )
        SELECT quantity, bucket_index, measured_at, value_text, quality, reason,
               sample_count, comparison_version
        FROM ranked WHERE candidate_rank = 1 ORDER BY quantity, bucket_index
    """).bindparams(
        bindparam("from", type_=UTCDateTime()),
        bindparam("to", type_=UTCDateTime()),
        bindparam("quantities", expanding=True),
    )
    return statement.columns(measured_at=UTCDateTime())


def chart_parameters(query: dict[str, Any], sensor: dict[str, Any]) -> dict[str, Any]:
    """Bind validated catalog identity, quantities and exact interval arithmetic."""
    return {**query, "gateway_id": sensor["gateway_id"],
            "quantities": tuple(domain["quantity"] for domain in sensor["quantities"]),
            "duration_us": duration_microseconds(query["from"], query["to"])}


def read_chart_rows(session: Session, query: dict[str, Any], sensor: dict[str, Any]) -> list[StorageRow]:
    """Return at most two times point_count rows; never load raw history in Python."""
    return list(session.execute(
        chart_statement(session.get_bind().dialect.name), chart_parameters(query, sensor)
    ).mappings())
