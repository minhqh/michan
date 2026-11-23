"""Historical examples checked against published HTTP and unchanged Gateway drafts."""

import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tests.command_contract_support import candidate, wire_validator
from tests.contract.test_command_http import validate


@pytest.mark.parametrize(
    "example", candidate("examples.json")["http"], ids=lambda e: e["name"]
)
def test_http_examples_against_runtime_and_published_contract(auth_app, example):
    validate(example["value"], example["schema"])
    document = auth_app.api.openapi()
    name = {"Command": "CommandDTO", "CommandRequest": "CreateCommandRequest"}.get(
        example["schema"], example["schema"]
    )
    if name == "CreateCommandRequest":
        rules = document["paths"]["/api/v1/commands"]["post"]["requestBody"]["content"][
            "application/json"
        ]["schema"]
    elif name == "CommandProblem":
        rules = document["paths"]["/api/v1/commands"]["post"]["responses"]["409"][
            "content"
        ]["application/problem+json"]["schema"]
    else:
        rules = document["components"]["schemas"][name]
    Draft202012Validator(
        {**rules, "components": document["components"]}, format_checker=FormatChecker()
    ).validate(example["value"])


@pytest.mark.parametrize(
    "example", candidate("examples.json")["gateway"], ids=lambda e: e["name"]
)
def test_gateway_examples_closed_union_and_runtime_inputs(example):
    from michan_backend.commands.wire import INPUTS
    from michan_backend.gateway.protocol import parse, validate_direction

    frame = example["value"]
    wire_validator().validate(frame)
    if frame["type"] in INPUTS:
        validate_direction(parse(json.dumps(frame, ensure_ascii=False, allow_nan=False)), frame["gateway_id"], 2)
