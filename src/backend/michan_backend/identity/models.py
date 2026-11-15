"""Persistent user accounts and hashed bearer sessions with explicit integrity constraints."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from michan_backend.common.db import Base, UTCDateTime


class User(Base):
    """Persistent account with canonical username, password hash and current role."""
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('HOME_USER', 'ADMIN')", name="valid_role"),
    )

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    # Explicit deterministic byte equality, independent of database locale.
    username_normalized: Mapped[str] = mapped_column(
        String(256, collation="BINARY").with_variant(String(256, collation="C"), "postgresql"),
        unique=True,
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class AuthSession(Base):
    """Hashed bearer credential with fixed expiration and optional revocation time."""
    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="positive_lifetime"),
    )

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
