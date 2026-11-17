"""Draft drift checks plus actual responses. Not a substitute for partner review."""

import json
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

from tests.auth_support import bearer, login
from tests.contract.test_openapi_consistency import contract_shape
from tests.integration.test_core_flows import NLP, sensor

DOCUMENT = json.loads(
    (
        Path(__file__).resolve().parents[4]
        / "src/backend/contracts/drafts/core/openapi.core.draft.json"
    ).read_text(encoding="utf-8")
)
ADDITIONS = {
    "/api/v1/voice-commands",
    "/api/v1/suggestions",
    "/api/v1/suggestions/{suggestion_id}/decision",
    "/api/v1/alerts",
}


def validate_response(response, path, method):
    media = response.headers["content-type"].split(";")[0]
    schema = DOCUMENT["paths"][path][method]["responses"][str(response.status_code)][
        "content"
    ][media]["schema"]
    Draft202012Validator(
        schema | {"components": DOCUMENT["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


def test_core_candidate_valid_and_exact_operations(auth_app):
    validate(DOCUMENT)
    actual = auth_app.api.openapi()
    assert actual["paths"].keys() == DOCUMENT["paths"].keys()
    assert sum(map(len, actual["paths"].values())) == 19
    assert DOCUMENT["x-status"] == "DRAFT-IMPLEMENTED-REVIEW-PENDING"
    for path in ADDITIONS:
        assert actual["paths"][path].keys() == DOCUMENT["paths"][path].keys()
        for method, expected in DOCUMENT["paths"][path].items():
            operation = actual["paths"][path][method]
            assert operation["security"] == [{"BearerSession": []}]
            assert operation["operationId"] == expected["operationId"]
            assert operation.get("parameters", []) == expected.get("parameters", [])
            # Documentation annotations may grow without changing wire constraints.
            received_body = operation.get("requestBody", {})
            expected_body = expected.get("requestBody", {})
            assert received_body.get("required") == expected_body.get("required")
            assert received_body.get("content", {}).keys() == expected_body.get("content", {}).keys()
            for media, entry in expected_body.get("content", {}).items():
                assert contract_shape(
                    actual, received_body["content"][media]["schema"]
                ) == contract_shape(DOCUMENT, entry["schema"])
            assert operation["responses"].keys() == expected["responses"].keys()
            for status, response in expected["responses"].items():
                received = operation["responses"][status]
                assert (
                    received.get("content", {}).keys()
                    == response.get("content", {}).keys()
                )
                for media, entry in response.get("content", {}).items():
                    assert contract_shape(
                        actual, received["content"][media]["schema"]
                    ) == contract_shape(DOCUMENT, entry["schema"])


def test_core_actual_success_conflict_and_auth_documents(
    auth_client, auth_app, dashboard, fake_clock
):
    auth_app.state.voice.adapter = NLP(("GET_ENV_STATUS", 0.9))
    h = bearer(login(auth_client)["access_token"])
    body = {"client_request_id": str(uuid4()), "text": "environment"}
    r = auth_client.post("/api/v1/voice-commands", headers=h, json=body)
    assert r.status_code == 200
    validate_response(r, "/api/v1/voice-commands", "post")
    # Recognized command but no Gateway: durable rejection is a command result.
    auth_app.state.voice.adapter = NLP(("TURN_ON_FAN", 0.9))
    r = auth_client.post(
        "/api/v1/voice-commands",
        headers=h,
        json=body | {"client_request_id": str(uuid4())},
    )
    assert r.status_code == 409
    validate_response(r, "/api/v1/voice-commands", "post")
    dashboard.record_confirmed(
        {
            "device_id": "fan-01",
            "state": "OFF",
            "observed_at": fake_clock.utcnow(),
            "last_command_id": None,
            "manual_override_until": None,
            "source_revision": 1,
            "source_kind": "DRAFT_MOCK",
        }
    )
    sensor(auth_app, fake_clock)
    r = auth_client.get("/api/v1/suggestions", headers=h)
    validate_response(r, "/api/v1/suggestions", "get")
    suggestion = r.json()["items"][0]
    r = auth_client.post(
        "/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision",
        headers=h,
        json={"decision": "DECLINE"},
    )
    validate_response(r, "/api/v1/suggestions/{suggestion_id}/decision", "post")
    for path in ("/api/v1/alerts", "/api/v1/suggestions"):
        r = auth_client.get(path, headers=h)
        validate_response(r, path, "get")
        unauthorized = auth_client.get(path)
        assert unauthorized.status_code == 401
        validate_response(unauthorized, path, "get")
