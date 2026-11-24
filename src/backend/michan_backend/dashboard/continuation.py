"""Persisted-key continuation v2, with legacy ascending v1 read compatibility."""

import base64
import hmac
import json
import re
from datetime import timedelta
from typing import Any

from michan_backend.common.clock import utc_rfc3339
from michan_backend.common.errors import Problem

from .canonical import identifier, strict_json, timestamp

PREFIX = b"michan-dashboard-history-v1:"
FIELDS = {
    "v",
    "subject",
    "catalog_id",
    "from",
    "to",
    "gateway_id",
    "sensor_id",
    "page_size",
    "fence",
    "last",
}


def packed(payload: dict[str, Any]) -> bytes:
    """Encode continuation payloads in stable compact UTF-8 JSON form."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False
    ).encode("utf-8")


def b64(value: bytes) -> str:
    """Encode bytes using canonical URL-safe Base64 without padding."""
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def encode(payload: dict[str, Any], key: bytes) -> str:
    """Authenticate a continuation payload with the persisted catalog signing key."""
    raw = packed(payload)
    return b64(raw) + "." + b64(hmac.digest(key, PREFIX + raw, "sha256"))


def decode(
    token: str,
    key: bytes,
    subject: str,
    catalog_id: str,
    committed_revision: int
) -> dict[str, Any]:
    """Verify signature, canonical encoding, subject, catalog and snapshot fence."""
    try:
        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= 8192
            or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token)
        ):
            raise ValueError

        a, b = token.split(".")
        raw, mac = (base64.urlsafe_b64decode(v + "=" * ((-len(v)) % 4)) for v in (a, b))
        if (
            b64(raw) != a
            or b64(mac) != b
            or not hmac.compare_digest(mac, hmac.digest(key, PREFIX + raw, "sha256"))
        ):
            raise ValueError

        value = strict_json(raw)
        if type(value) is not dict or packed(value) != raw:
            raise ValueError

        version = value.get("v")
        if type(version) is not int or version not in (1, 2):
            raise ValueError
        if set(value) != (FIELDS if version == 1 else FIELDS | {"order"}):
            raise ValueError
        if version == 2 and value["order"] not in ("asc", "desc"):
            raise ValueError

        for name, low, high in (
            ("fence", 0, committed_revision),
            ("page_size", 1, 1000),
        ):
            if type(value[name]) is not int or not low <= value[name] <= high:
                raise ValueError

        if (
            value["subject"] != subject
            or value["catalog_id"] != catalog_id
            or not isinstance(value["subject"], str)
            or not isinstance(value["catalog_id"], str)
        ):
            raise ValueError

        for name in ("from", "to"):
            if utc_rfc3339(timestamp(value[name])) != value[name]:
                raise ValueError

        if (
            not timedelta(0)
            < timestamp(value["to"]) - timestamp(value["from"])
            <= timedelta(days=7)
        ):
            raise ValueError

        for name in ("gateway_id", "sensor_id"):
            if value[name] is not None:
                identifier(value[name], 64 if name == "gateway_id" else 128)

        last = value["last"]
        if type(last) is not dict or set(last) != {
            "measured_at",
            "gateway_id",
            "event_id",
        }:
            raise ValueError

        if utc_rfc3339(timestamp(last["measured_at"])) != last["measured_at"]:
            raise ValueError

        identifier(last["gateway_id"], 64)
        identifier(last["event_id"])

        return value
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError):
        raise Problem(
            "VALIDATION_ERROR",
            errors=[{"field": "continuation", "code": "invalid_value"}],
        ) from None
