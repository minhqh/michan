"""Explicit 004 candidate loader. Never silently substitutes a shared contract."""

import json
from decimal import Decimal
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

DIRECTORY = (
    Path(__file__).resolve().parents[3] / "src/backend/contracts/drafts/commands"
)


def candidate(name):
    return json.loads((DIRECTORY / name).read_text(encoding="utf-8"))


def wire_validator(version=2):
    if version == 2:
        schema = candidate("gateway-wire-v2.schema.json")
    elif version == 3:
        path = DIRECTORY.parent / "core/gateway-wire-v3.schema.json"
        schema = json.loads(path.read_bytes(), parse_float=Decimal)
    else:
        raise ValueError("Unsupported command contract version")
    return Draft202012Validator(schema, format_checker=FormatChecker())
