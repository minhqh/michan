"""Validate the explicitly unpromoted draft; not shared-contract acceptance."""
import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tests.contract.test_gateway_handshake import DRAFT

SCHEMA = json.loads(DRAFT.read_bytes())
EXAMPLES = json.loads((DRAFT.parent / "examples.json").read_bytes())["examples"]


def test_draft_schema_is_valid():
    Draft202012Validator.check_schema(SCHEMA)
    assert SCHEMA["x-status"] == "DRAFT"


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda item: item["name"])
def test_draft_example_definition_and_frame_union(example):
    validator = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/" + example["schema_def"]},
                                     format_checker=FormatChecker())
    validator.validate(example["value"])
    if example["schema_def"] not in {"handshake", "handshakeDenial"}:
        Draft202012Validator(SCHEMA, format_checker=FormatChecker()).validate(example["value"])
