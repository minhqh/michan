"""Credential primitives, with no database or transport side effects."""
import secrets
import unicodedata
from hashlib import sha256

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from michan_backend.common.db import DataIntegrityError

_password_hash = PasswordHash.recommended()


def display_username(value: str) -> str:
    """Validate and normalize the display spelling of a username."""
    if not isinstance(value, str):
        raise ValueError("Username must be text")  # noqa: TRY004 - Input validators expose ValueError for invalid usernames.

    value = value.strip()
    if (
        not 1 <= len(value) <= 64
        or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value)
    ):
        raise ValueError("Invalid username")
    return value


def normalize_username(value: str) -> str:
    """Produce the canonical username used for case-insensitive identity lookup."""
    return display_username(value).casefold()


def validate_password(value: str) -> str:
    """Validate password input without trimming or changing its characters."""
    if not isinstance(value, str) or not 8 <= len(value) <= 128:
        raise ValueError("Invalid password length or type")

    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Invalid Unicode text") from None

    return value


def hash_password(password: str) -> str:
    """Hash a validated password with the configured Argon2 password hasher."""
    return _password_hash.hash(validate_password(password))


def verify_password(password: str, encoded_hash: str) -> bool:
    """Return password-match status; treat an unreadable stored hash as corrupt data."""
    try:
        return _password_hash.verify(password, encoded_hash)
    except (UnknownHashError, ValueError):
        raise DataIntegrityError() from None


def new_token() -> str:
    """Generate a cryptographically random opaque bearer-session token."""
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    """Hash a raw token for lookup without storing the bearer credential itself."""
    return sha256(token.encode("utf-8")).hexdigest()
