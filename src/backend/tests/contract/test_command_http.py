"""TC-C01/C07: actual HTTP against the explicit004 draft, before implementation."""

from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.command_contract_support import candidate

URL = "/api/v1/commands"


def body(**changes):
    return {
        "client_request_id": str(uuid4()),
        "device_id": "fan-01",
        "requested_state": "ON",
    } | changes


def validate(value, name):
    document = candidate("openapi.commands.draft.json")
    Draft202012Validator(
        {"$ref": "#/components/schemas/" + name, "components": document["components"]},
        format_checker=FormatChecker(),
    ).validate(value)
