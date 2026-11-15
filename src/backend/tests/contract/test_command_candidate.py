"""Deliberate004 candidate comparison; shared promotion gate remains separate."""

import json

from tests.command_contract_support import candidate, wire_validator
from tests.contract.test_auth_api import DOCUMENT
from tests.contract.test_openapi_consistency import contract_shape, resolve


def test_existing_twelve_operations_preserve_contract_except_declared_device_delta(
    auth_app,
):
    generated = auth_app.api.openapi()
    draft = candidate("openapi.commands.draft.json")
    for path, operations in DOCUMENT["paths"].items():
        for method, baseline in operations.items():
            actual = generated["paths"][path][method]
            assert actual["operationId"] == baseline["operationId"]
            assert actual.get("security") == baseline.get(
                "security", DOCUMENT["security"]
            )
            assert actual["responses"].keys() == baseline["responses"].keys()
            for status in baseline["responses"]:
                # Device's two explicit additions are checked against004; all other
                # operations/errors remain constrained by the shared baseline.
                document = (
                    draft if path == "/api/v1/devices" and status == "200" else DOCUMENT
                )
                expected = resolve(
                    document, document["paths"][path][method]["responses"][status]
                )
                received = actual["responses"][status]
                assert (
                    received.get("headers", {}).keys()
                    == expected.get("headers", {}).keys()
                )
                assert (
                    received.get("content", {}).keys()
                    == expected.get("content", {}).keys()
                )
                for media, entry in expected.get("content", {}).items():
                    assert contract_shape(document, entry["schema"]) == contract_shape(
                        generated, received["content"][media]["schema"]
                    ), (path, status)


def test_all_fifteen_candidate_operations_match_independent_draft(auth_app):
    generated = auth_app.api.openapi()
    draft = candidate("openapi.commands.draft.json")
    # 005–008 add four explicitly declared HTTP operations. Preserve all fifteen
    # 004 operations; their contracts below are still compared independently.
    additions = {"/api/v1/voice-commands", "/api/v1/suggestions", "/api/v1/suggestions/{suggestion_id}/decision", "/api/v1/alerts"}
    assert set(generated["paths"]) == set(draft["paths"]) | additions
    assert sum(len(operations) for operations in generated["paths"].values()) == 19
    for path in (
        "/api/v1/commands",
        "/api/v1/commands/{cmd_id}",
        "/api/v1/command-logs",
    ):
        for method, expected in draft["paths"][path].items():
            actual = generated["paths"][path][method]
            assert actual["operationId"] == expected["operationId"]
            assert actual.get("security") == expected.get("security", draft["security"])
            assert actual["responses"].keys() == expected["responses"].keys()
            for status, response in expected["responses"].items():
                response = resolve(draft, response)
                received = actual["responses"][status]
                assert (
                    received.get("headers", {}).keys()
                    == response.get("headers", {}).keys()
                )
                for media, entry in response.get("content", {}).items():
                    assert contract_shape(draft, entry["schema"]) == contract_shape(
                        generated, received["content"][media]["schema"]
                    ), (path, status)

            def params(operation, document):
                return {
                    (p["in"], p["name"]): (
                        p.get("required", False),
                        contract_shape(document, p["schema"]),
                    )
                    for p in operation.get("parameters", [])
                }

            assert params(actual, generated) == params(expected, draft)
            if "requestBody" in expected:
                assert contract_shape(
                    draft,
                    expected["requestBody"]["content"]["application/json"]["schema"],
                ) == contract_shape(
                    generated,
                    actual["requestBody"]["content"]["application/json"]["schema"],
                )


def test_candidate_is_explicit_draft_with_fifteen_operations():
    document = candidate("openapi.commands.draft.json")
    assert sum(len(ops) for ops in document["paths"].values()) == 15
    wire_validator().check_schema(candidate("gateway-wire-v2.schema.json"))
    assert isinstance(json.dumps(candidate("examples.json")), str)
