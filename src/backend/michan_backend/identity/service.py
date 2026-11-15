"""Identity use cases. All persistent writes acquire the shared guard first."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import DataIntegrityError, write_transaction
from michan_backend.common.errors import Problem

from . import repository
from .models import User
from .security import (
    hash_password,
    new_token,
    normalize_username,
    token_digest,
    verify_password,
)


@dataclass(frozen=True)
class Principal:
    """Authenticated session identity and current role, detached from ORM state."""
    session_id: str
    user_id: str
    username: str
    role: str
    created_at: datetime

    def public_user(self) -> dict[str, Any]:
        """Return the safe account projection associated with this principal."""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role,
            "created_at": self.created_at
        }


@dataclass(frozen=True)
class LoginResult:
    """New raw bearer token, expiration and safe user projection from login."""
    access_token: str = field(repr=False)
    expires_at: datetime
    user: dict[str, Any]


class IdentityService:
    """Coordinate authentication and guarded account/session mutations."""
    def __init__(
        self,
        sessions: sessionmaker[Session],
        clock: Clock,
        settings: Settings
    ) -> None:
        """Bind persistence/clock/settings and prepare a dummy password hash for login timing."""
        self.sessions = sessions
        self.clock = clock
        self.settings = settings
        # No fixed credential; an unknown username still executes Argon2 once.
        self._dummy_hash = hash_password(new_token())

    def login(self, username: str, password: str) -> LoginResult:
        """Verify credentials outside the guard, then revalidate and create a session."""
        normalized = normalize_username(username)
        with self.sessions() as session:
            repository.ensure_identity_ready(session)
            user = repository.user_by_username(session, normalized)
            user_id = user.user_id if user else None
            checked_hash = user.password_hash if user else self._dummy_hash

        verified = verify_password(password, checked_hash)  # no transaction/guard held
        if not verified or user_id is None:
            raise Problem("INVALID_CREDENTIALS")

        def create(session: Session) -> LoginResult:
            """Recheck the verified account and persist a new hashed session credential."""
            repository.ensure_identity_ready(session)
            current = session.get(User, user_id)
            if (
                current is None
                or current.username_normalized != normalized
                or current.password_hash != checked_hash
            ):
                raise Problem("INVALID_CREDENTIALS")

            if current.role not in {"HOME_USER", "ADMIN"}:
                raise DataIntegrityError()

            issued = self.clock.utcnow()
            expiry = issued + timedelta(seconds=self.settings.session_ttl_seconds)
            token = new_token()
            repository.create_session(
                session,
                session_id=str(uuid4()),
                user_id=current.user_id,
                digest=token_digest(token),
                created_at=issued,
                expires_at=expiry
            )

            return LoginResult(
                token,
                expiry,
                {
                    "user_id": current.user_id,
                    "username": current.username,
                    "role": current.role,
                    "created_at": current.created_at
                }
            )

        return write_transaction(
            self.sessions,
            create,
            max_attempts=self.settings.db_tx_max_attempts
        )

    def authenticate(self, token: str | None) -> Principal:
        """Resolve an opaque token to a live session and current authorized role."""
        if not token:
            raise Problem("SESSION_INVALID")

        try:
            digest = token_digest(token)
        except UnicodeEncodeError:
            raise Problem("SESSION_INVALID") from None

        with self.sessions() as session:
            auth, user = repository.valid_session(session, digest, self.clock.utcnow())
            if user.role not in {"HOME_USER", "ADMIN"}:
                raise DataIntegrityError()

            return Principal(
                auth.session_id,
                user.user_id,
                user.username,
                user.role,
                user.created_at
            )

    def logout(self, token: str) -> None:
        """Revoke the session durably, then notify frontend event subscribers."""
        digest = token_digest(token)
        def revoke(session: Session) -> None:
            """Validate and revoke the current session under the mutation guard."""
            now = self.clock.utcnow()
            auth, _user = repository.valid_session(session, digest, now)
            repository.revoke_session(session, auth.session_id, now)

        write_transaction(
            self.sessions,
            revoke,
            max_attempts=self.settings.db_tx_max_attempts
        )
        if hasattr(self, "events"):
            self.events.revoke(digest)


    def bootstrap_admin(self, username: str, password: str) -> bool:
        """Initialize the first Admin and default settings atomically."""
        from michan_backend.common.db import MutationGuard, without_mutation
        from michan_backend.system_settings.models import (
            GatewaySyncState,
            SystemSettings,
        )

        from .security import display_username
        display = display_username(username)
        normalized = normalize_username(username)
        encoded = hash_password(password)

        def initialize(session: Session) -> bool:
            """Create initial account/settings state or roll back a validated no-op."""
            guard = session.get(MutationGuard, 1)
            if guard.initialized_at is not None:
                repository.check_bootstrap_integrity(
                    session,
                    self.settings.gateway_id
                )
                return without_mutation(False)

            if repository.has_business_rows(session):
                raise DataIntegrityError()

            now = self.clock.utcnow()
            admin = repository.insert_user(
                session, display, normalized,
                encoded, "ADMIN", now
            )
            session.add(SystemSettings(
                settings_id=1,
                automation_mode="Suggest",
                temperature_threshold_tenths=320,
                away_mode=False,
                confirm_override_enabled=True,
                max_sensor_age_seconds=30,
                suggestion_ttl_seconds=60,
                settings_version=1,
                updated_by=admin.user_id,
                updated_at=now,
            ))
            session.flush()
            session.add(GatewaySyncState(
                settings_id=1,
                gateway_id=self.settings.gateway_id,
                desired_gateway_version=1
            ))
            session.flush()
            guard.initialized_at = now
            return True

        return write_transaction(
            self.sessions,
            initialize,
            max_attempts=self.settings.db_tx_max_attempts
        )

    def _require_admin_session(self, session: Session, token: str) -> User:
        """Revalidate the token and require the account's current Admin role."""
        _auth, actor = repository.valid_session(
            session,
            token_digest(token),
            self.clock.utcnow()
        )
        if actor.role != "ADMIN":
            raise Problem("FORBIDDEN")

        return actor

    def create_user(
        self,
        token: str,
        username: str,
        password: str,
        role: str
    ) -> dict[str, Any]:
        """Create an account after transactional Admin and uniqueness checks."""
        from sqlalchemy.exc import IntegrityError

        from .security import display_username
        if role not in {"HOME_USER", "ADMIN"}:
            raise Problem("VALIDATION_ERROR")

        display, normalized = display_username(username), normalize_username(username)
        # Admission/auth already passed; never hold the guard for Argon2.
        encoded = hash_password(password)

        def create(session: Session) -> dict[str, Any]:
            """Insert the prehashed account only while the actor still has Admin access."""
            self._require_admin_session(session, token)
            if repository.user_by_username(session, normalized) is not None:
                raise Problem("USERNAME_CONFLICT")

            user = repository.insert_user(
                session,
                display,
                normalized,
                encoded,
                role,
                self.clock.utcnow()
            )

            return repository.public_user(user)

        try:
            return write_transaction(
                self.sessions,
                create,
                max_attempts=self.settings.db_tx_max_attempts
            )
        except IntegrityError as error:
            if repository.is_username_conflict(error):
                raise Problem("USERNAME_CONFLICT") from None

            raise

    def list_users(self, token: str, limit: int, offset: int) -> dict[str, Any]:
        """Authorize an Admin and return safe paginated account projections."""
        with self.sessions() as session:
            # Read revalidation; no write guard needed.
            self._require_admin_session(session, token)
            users, total = repository.list_users(session, limit, offset)

            return {"items": [repository.public_user(user) for user in users],
                "total": total, "limit": limit, "offset": offset}

    def change_role(self, token: str, user_id: str, role: str) -> dict[str, Any]:
        """Change a role, preserving an Admin and revoking the target's sessions."""
        from michan_backend.common.db import without_mutation
        if role not in {"HOME_USER", "ADMIN"}:
            raise Problem("VALIDATION_ERROR")

        def change(session: Session) -> dict[str, Any]:
            """Apply the role transition or return an unchanged account via rollback."""
            self._require_admin_session(session, token)
            target = session.get(User, user_id)
            if target is None:
                raise Problem("USER_NOT_FOUND")

            if target.role == role:
                return without_mutation(repository.public_user(target))

            if (
                target.role == "ADMIN"
                and role == "HOME_USER"
                and repository.admin_count(session) <= 1
            ):
                raise Problem("LAST_ADMIN_CONFLICT")

            target.role = role
            session.flush()
            repository.revoke_user_sessions(session, target.user_id, self.clock.utcnow())

            return repository.public_user(target)

        return write_transaction(
            self.sessions,
            change,
            max_attempts=self.settings.db_tx_max_attempts
        )
