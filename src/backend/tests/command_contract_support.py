"""Explicit 004 candidate loader. Never silently substitutes a shared contract."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

DIRECTORY = (
    Path(__file__).resolve().parents[3] / "src/backend/contracts/drafts/commands"
)


def candidate(name):
    return json.loads((DIRECTORY / name).read_text(encoding="utf-8"))


def wire_validator():
    return Draft202012Validator(
        candidate("gateway-wire-v2.schema.json"), format_checker=FormatChecker()
    )
