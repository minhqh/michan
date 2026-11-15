"""T072 preparation: draft parity only until the recorded human promotion gate.

Actual transport frames use the same definition AND root-union validator through
test_gateway_handshake.validate. This does not claim shared-contract acceptance.
"""
import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from tests.contract.test_gateway_handshake import DRAFT, validate

SCHEMA = json.loads(DRAFT.read_bytes())
EXAMPLES = json.loads((DRAFT.parent / "examples.json").read_bytes())["examples"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda item: item["name"])
def test_closed_wire_definitions_reject_unreviewed_fields(example):
    value = dict(example["value"], unreviewed_field=True)
    with pytest.raises(ValidationError):
        validate(value, example["schema_def"])


@pytest.mark.parametrize("example", [item for item in EXAMPLES
                                  if item["schema_def"] in {"handshake", "handshakeDenial"}],
                         ids=lambda item: item["name"])
def test_handshake_definitions_are_not_websocket_messages(example):
    validate(example["value"], example["schema_def"])
    with pytest.raises(ValidationError):
        Draft202012Validator(SCHEMA, format_checker=FormatChecker()).validate(example["value"])
