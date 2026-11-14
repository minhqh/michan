"""Credential primitives, with no database or transport side effects."""
import secrets
import unicodedata
from hashlib import sha256

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from michan_backend.common.db import DataIntegrityError

_password_hash = PasswordHash.recommended()


def display_username(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Username must be text")  # noqa: TRY004 - Input validators expose ValueError for invalid usernames.
    value = value.strip()
    if not 1 <= len(value) <= 64 or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise ValueError("Invalid username")
    return value


def normalize_username(value: str) -> str:
    return display_username(value).casefold()


def validate_password(value: str) -> str:
    if not isinstance(value, str) or not 8 <= len(value) <= 128:
        raise ValueError("Invalid password length or type")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Invalid Unicode text") from None
    return value


def hash_password(password: str) -> str:
    return _password_hash.hash(validate_password(password))


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        return _password_hash.verify(password, encoded_hash)
    except (UnknownHashError, ValueError):
        raise DataIntegrityError() from None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()
