"""Queries run inside caller-owned sessions; writes require a held mutation guard."""
from datetime import datetime

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError, MutationGuard
from michan_backend.common.errors import Problem

from .models import AuthSession, User


def ensure_identity_ready(session: Session):
    guard = session.get(MutationGuard, 1)
    if guard is None:
        raise DataIntegrityError()
    if guard.initialized_at is None:
        from michan_backend.system_settings.models import (
            GatewaySyncState,
            SystemSettings,
        )
        if any(session.scalar(select(exists().select_from(model)))
               for model in (User, AuthSession, SystemSettings, GatewaySyncState)):
            raise DataIntegrityError()
        raise Problem("SETUP_REQUIRED")
    if not session.scalar(select(exists().where(User.role == "ADMIN"))):
        raise DataIntegrityError()


def user_by_username(session: Session, normalized: str) -> User | None:
    return session.scalar(select(User).where(User.username_normalized == normalized))


def valid_session(session: Session, digest: str, now: datetime):
    row = session.execute(
        select(AuthSession, User).join(User, AuthSession.user_id == User.user_id)
        .where(AuthSession.token_hash == digest, AuthSession.revoked_at.is_(None),
               AuthSession.expires_at > now)
    ).first()
    if row is None:
        raise Problem("SESSION_INVALID")
    return row


def create_session(session: Session, *, session_id, user_id, digest, created_at, expires_at):
    session.add(AuthSession(session_id=session_id, user_id=user_id, token_hash=digest,
                            created_at=created_at, expires_at=expires_at))
    session.flush()


def revoke_session(session: Session, session_id: str, now: datetime):
    session.execute(update(AuthSession).where(AuthSession.session_id == session_id)
                    .values(revoked_at=now))


def revoke_user_sessions(session: Session, user_id: str, now: datetime):
    """Revoke the user's active sessions within the caller's transaction."""
    session.execute(update(AuthSession).where(AuthSession.user_id == user_id,
                    AuthSession.revoked_at.is_(None)).values(revoked_at=now))


def public_user(user):
    return {"user_id": user.user_id, "username": user.username, "role": user.role, "created_at": user.created_at}


def insert_user(session, display, normalized, password_hash, role, now):
    from uuid import uuid4
    user = User(user_id=str(uuid4()), username=display, username_normalized=normalized,
                password_hash=password_hash, role=role, created_at=now)
    session.add(user)
    session.flush()
    return user


def admin_count(session):
    from sqlalchemy import func
    return session.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN"))


def list_users(session, limit, offset):
    from sqlalchemy import func
    total = session.scalar(select(func.count()).select_from(User))
    if offset >= total:
        return [], total
    users = session.scalars(select(User).order_by(User.created_at, User.user_id).limit(limit).offset(offset)).all()
    return users, total


def is_username_conflict(error):
    original = error.orig
    return (getattr(getattr(original, "diag", None), "constraint_name", None) == "uq_users_username_normalized"
            or "UNIQUE constraint failed: users.username_normalized" in str(original))


def has_business_rows(session):
    from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
    return any(session.scalar(select(exists().select_from(model)))
               for model in (User, AuthSession, SystemSettings, GatewaySyncState))


def check_bootstrap_integrity(session, gateway_id):
    """A repeated bootstrap checks completeness; it never repairs or resets."""
    from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
    settings = session.get(SystemSettings, 1)
    sync = session.get(GatewaySyncState, 1)
    if settings is None or sync is None or admin_count(session) < 1:
        raise DataIntegrityError()
    integer_values = (settings.temperature_threshold_tenths, settings.max_sensor_age_seconds,
                      settings.suggestion_ttl_seconds, settings.settings_version,
                      sync.desired_gateway_version)
    if any(type(value) is not int for value in integer_values):
        raise DataIntegrityError()
    if sync.acknowledged_gateway_version is not None and type(sync.acknowledged_gateway_version) is not int:
        raise DataIntegrityError()
    if not (
        settings.automation_mode in {"Suggest", "Auto"}
        and 0 <= settings.temperature_threshold_tenths <= 500
        and 1 <= settings.max_sensor_age_seconds <= 3600
        and 1 <= settings.suggestion_ttl_seconds <= 3600
        and settings.settings_version >= sync.desired_gateway_version >= 1
        and ((sync.acknowledged_gateway_version is None and sync.last_ack_at is None)
             or (sync.acknowledged_gateway_version is not None and sync.last_ack_at is not None
                 and 1 <= sync.acknowledged_gateway_version <= sync.desired_gateway_version))
    ):
        raise DataIntegrityError()
    if sync.gateway_id != gateway_id:
        raise Problem("CONFIGURATION_ERROR")
