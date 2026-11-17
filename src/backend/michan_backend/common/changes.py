"""Transaction-local invalidations. Delivery is best effort; HTTP is authoritative."""

from sqlalchemy.orm import Session, UOWTransaction


def changed(
    session: Session,
    kind: str,
    resource_id: str,
    *,
    owner: str | None = None,
    version: int | None = None
) -> None:
    """Coalesce a resource invalidation inside the current session transaction."""
    session.info.setdefault("changes", {})[(kind, resource_id)] = {
        "type": kind,
        "resource_id": resource_id,
        "owner": owner,
        "resource_version": version,
    }


def publish_committed(session: Session) -> None:
    """Publish committed invalidations; delivery failure cannot undo the commit."""
    publisher = session.info.get("publisher")
    if publisher is not None:
        for value in session.info.pop("changes", {}).values():
            try:
                publisher.publish(**value)
            except Exception:  # noqa: BLE001 - Commit succeeded; event delivery cannot roll it back.
                import logging

                logging.getLogger(__name__).warning("EVENT_DELIVERY_UNAVAILABLE")


def track_models(session: Session, flush_context: UOWTransaction) -> None:
    """Collect invalidations after flush without exposing uncommitted changes."""
    for row in list(session.new) + list(session.dirty):
        table = getattr(row, "__tablename__", "")
        if table == "commands":
            changed(
                session,
                "command.updated",
                row.cmd_id,
                owner=row.user_id,
                version=row.result_version,
            )
            changed(session, "device.updated", row.device_id)
        elif table in {
            "device_controls",
            "device_confirmed_observations",
            "led_alert_observations",
        }:
            changed(session, "device.updated", row.device_id)
        elif table == "suggestions":
            changed(
                session,
                "suggestion.updated",
                row.suggestion_id,
                version=row.version
            )
        elif table == "alerts":
            changed(session, "alert.updated", row.alert_id, version=row.version)
