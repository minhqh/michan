"""Published contract drift, examples and actual responses; partner review is separate."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from openapi_spec_validator import validate

from tests.auth_support import bearer, login
from tests.contract.test_openapi_consistency import contract_shape, resolve
from tests.http_contract_support import CONTRACTS, DOCUMENT
from tests.integration.test_core_flows import NLP, sensor


def validate_response(response, path, method):
    media = response.headers["content-type"].split(";")[0]
    entry = resolve(
        DOCUMENT, DOCUMENT["paths"][path][method]["responses"][str(response.status_code)]
    )
    schema = entry["content"][media]["schema"]
    Draft202012Validator(
        schema | {"components": DOCUMENT["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


def test_published_contract_valid_and_exact_operations(auth_app):
    validate(DOCUMENT)
    actual = auth_app.api.openapi()
    assert actual["paths"].keys() == DOCUMENT["paths"].keys()
    assert sum(map(len, actual["paths"].values())) == 20
    assert DOCUMENT["x-status"] == DOCUMENT["x-contract-status"] == "PUBLISHED"
    assert DOCUMENT["info"]["version"] == actual["info"]["version"] == "1.1.0"
    assert DOCUMENT["x-publication"]["partner_review"] == dict.fromkeys(("FE", "HW", "AI"), "PENDING")
    for path in DOCUMENT["paths"]:
        assert actual["paths"][path].keys() == DOCUMENT["paths"][path].keys()
        for method, expected in DOCUMENT["paths"][path].items():
            operation = actual["paths"][path][method]
            assert operation.get("security", actual.get("security")) == expected.get(
                "security", DOCUMENT.get("security")
            )
            assert operation["operationId"] == expected["operationId"]
            def parameters(document, value):
                return {
                    (p["in"], p["name"]): (
                        p.get("required", False), contract_shape(document, p["schema"])
                    )
                    for p in value.get("parameters", [])
                }
            assert parameters(actual, operation) == parameters(DOCUMENT, expected)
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
                response = resolve(DOCUMENT, response)
                received = operation["responses"][status]
                assert received.get("headers", {}).keys() == response.get("headers", {}).keys()
                for name, header in response.get("headers", {}).items():
                    assert contract_shape(actual, received["headers"][name]["schema"]) == (
                        contract_shape(DOCUMENT, header["schema"])
                    )
                assert (
                    received.get("content", {}).keys()
                    == response.get("content", {}).keys()
                )
                for media, entry in response.get("content", {}).items():
                    assert contract_shape(
                        actual, received["content"][media]["schema"]
                    ) == contract_shape(DOCUMENT, entry["schema"])


def test_core_examples_validate_against_published_contract_and_runtime(auth_app):
    # Exact decimals avoid binary-float multipleOf false negatives for temperatures.
    published = json.loads(json.dumps(DOCUMENT), parse_float=Decimal)
    actual = json.loads(json.dumps(auth_app.api.openapi()), parse_float=Decimal)
    checked = set()

    def check(media, runtime, label):
        assert media.keys() == runtime.keys(), label
        for content_type, entry in media.items():
            values = ([entry["example"]] if "example" in entry else []) + [
                example["value"] for example in entry.get("examples", {}).values()
            ]
            for value in values:
                for document, schema in (
                    (published, entry["schema"]),
                    (actual, runtime[content_type]["schema"]),
                ):
                    Draft202012Validator(
                        schema | {"components": document["components"]},
                        format_checker=FormatChecker(),
                    ).validate(value)
                checked.add(label)

    for path, methods in published["paths"].items():
        for method, expected in methods.items():
            received = actual["paths"][path][method]
            check(expected.get("requestBody", {}).get("content", {}),
                  received.get("requestBody", {}).get("content", {}), (path, method, "request"))
            for status, response in expected["responses"].items():
                check(resolve(published, response).get("content", {}),
                      received["responses"][status].get("content", {}), (path, method, status))
    assert {
        ("/api/v1/voice-commands", "post", status) for status in ("request", "200", "202", "409", "422")
    } <= checked
    assert {
        ("/api/v1/suggestions", "get", "200"),
        ("/api/v1/suggestions/{suggestion_id}/decision", "post", "200"),
        ("/api/v1/alerts", "get", "200"),
    } <= checked


def test_published_role_and_realtime_inventory():
    from michan_backend.events.hub import TYPES

    admin = {"listUsers", "createUser", "changeUserRole", "patchSystemSettings", "listCommandLogs"}
    for methods in DOCUMENT["paths"].values():
        for operation in methods.values():
            roles = ([] if operation["operationId"] == "login" else ["ADMIN"]
                     if operation["operationId"] in admin else ["HOME_USER", "ADMIN"])
            assert operation["x-roles"] == roles
    assert set(DOCUMENT["x-websocket"]["event_types"]) == TYPES
    assert DOCUMENT["x-websocket"]["path"] == "/api/v1/events"
    assert set(DOCUMENT["x-baseline-delta"]["added_operations"]) == {
        "createCommand", "getCommand", "listCommandLogs", "createVoiceCommand",
        "listSuggestions", "decideSuggestion", "listAlerts",
    }
    assert DOCUMENT["x-websocket"]["contract"] == "frontend-api-guide.md#websocket"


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


def test_group_confirmation_links_and_independent_outcomes_match_contract(
    gateway_host, db_engine, monkeypatch
):
    from tests.fakes.command_peer import CommandPeer
    from tests.integration.test_command_nominal import wait_sync
    from tests.integration.test_core_transport import eventually
    from tests.recommender_support import item, response

    host = gateway_host
    peer = CommandPeer(host, version=3)
    try:
        wait_sync(db_engine)
        peer.handle(peer.until("alarm.desired"))
        headers = host.login()
        eventually(lambda: host.http.get("/api/v1/alerts", headers=headers).json(),
                   lambda body: body.get("alarm_output", {}).get("delivery_status") == "UNSUPPORTED")
        # Finish timer-driven readiness first, then keep both test clocks fixed
        # and publish a fresh observation. Schema validation must not consume
        # the 8-second LED freshness window on a loaded host.
        instant = datetime.now(UTC)

        class PeerDatetime:
            @staticmethod
            def now(timezone):
                return instant.astimezone(timezone)

        assert host.command("freeze", utc=instant.isoformat())["ok"]
        monkeypatch.setattr("tests.fakes.command_peer.datetime", PeerDatetime)
        peer.send({
            "type": "led.alert.state", "gateway_id": "test-gateway",
            "device_id": "led-01", "ledger_id": peer.ledger,
            "sync_id": peer.syncs["led-01"]["sync_id"], "report_sequence": 2,
            "source_revision": peer.revisions["led-01"], "state": "INACTIVE",
            "reasons": [], "observed_at": instant.isoformat(), "clock_status": "TRUSTED",
        })
        eventually(lambda: host.http.get("/api/v1/devices", headers=headers).json(),
                   lambda body: any(
                       device["device_id"] == "led-01"
                       and device["led_alert"]["observed_at"] is not None
                       and datetime.fromisoformat(device["led_alert"]["observed_at"]) == instant
                       for device in body["items"]
                   ))
        assert host.command("recommendation", payload=response(item("ACTION_SCENARIO")))["ok"]
        listing = host.http.get("/api/v1/suggestions", headers=headers)
        validate_response(listing, "/api/v1/suggestions", "get")
        group = listing.json()["items"][0]
        assert group["device_id"] is group["intent"] is group["cmd_id"] is None
        assert group["commands"] == []
        url = f"/api/v1/suggestions/{group['suggestion_id']}/decision"
        decision = host.http.post(url, headers=headers, json={"decision": "CONFIRM"})
        assert decision.status_code == 200, decision.text
        validate_response(decision, "/api/v1/suggestions/{suggestion_id}/decision", "post")
        accepted = decision.json()
        assert accepted["status"] == "CONFIRMED" and accepted["cmd_id"] is None
        assert len(accepted["commands"]) == 2
        assert host.http.post(url, headers=headers, json={"decision": "CONFIRM"}).json() == accepted
        for link in accepted["commands"]:
            pending = host.http.get("/api/v1/commands/" + link["cmd_id"], headers=headers)
            assert pending.json()["executed_status"] == "PENDING"
            validate_response(pending, "/api/v1/commands/{cmd_id}", "get")
        frames = [peer.until("command.execute"), peer.until("command.execute")]
        assert {f["cmd_id"] for f in frames} == {c["cmd_id"] for c in accepted["commands"]}
        for frame, success in zip(frames, (True, False), strict=True):
            peer.evidence(frame, success=success)
            assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
            result = host.http.get("/api/v1/commands/" + frame["cmd_id"], headers=headers)
            validate_response(result, "/api/v1/commands/{cmd_id}", "get")
            assert result.json()["executed_status"] == ("SUCCEEDED" if success else "FAILED")
        # A group decision remains a decision even when an individual action fails.
        assert host.http.post(url, headers=headers, json={"decision": "CONFIRM"}).json() == accepted
    finally:
        peer.close()


def test_decision_runtime_exclusive_input_is_documented(auth_client, auth_app, dashboard):
    from tests.recommender_support import item, ready

    auth_app.state.recommender.accept(ready(item("ACTION_SCENARIO")))
    headers = bearer(login(auth_client)["access_token"])
    suggestion = auth_client.get("/api/v1/suggestions", headers=headers).json()["items"][0]
    url = f"/api/v1/suggestions/{suggestion['suggestion_id']}/decision"
    schema = DOCUMENT["paths"]["/api/v1/suggestions/{suggestion_id}/decision"]["post"][
        "requestBody"
    ]["content"]["application/json"]["schema"]
    for body in ({}, {"decision": None, "text": None},
                 {"decision": "DECLINE", "text": "confirm"}):
        with pytest.raises(ValidationError):
            Draft202012Validator(schema).validate(body)
        result = auth_client.post(url, headers=headers, json=body)
        assert result.status_code == 422
        validate_response(result, "/api/v1/suggestions/{suggestion_id}/decision", "post")
    # Contextual text normalization/phrase recognition is a runtime-only rule.
    assert auth_client.post(url, headers=headers, json={"text": "unsupported"}).status_code == 422
    result = auth_client.post(url, headers=headers, json={"decision": "DECLINE", "text": None})
    assert result.status_code == 200 and result.json()["commands"] == []
    validate_response(result, "/api/v1/suggestions/{suggestion_id}/decision", "post")


def test_historical_candidate_is_superseded_without_losing_contract_content():
    archived = json.loads((CONTRACTS / "drafts/core/openapi.core.draft.json").read_text(encoding="utf-8"))
    assert archived["x-status"] == archived["x-contract-status"] == "SUPERSEDED"
    assert archived["info"]["version"] == "0.7.1-core-draft"
    assert archived["x-superseded-by"]["contract"] == "../../openapi.json"
    # The archived promotion record names its original successor, not every later release.
    assert archived["x-superseded-by"]["version"] == "1.0.0"
    previous = deepcopy(DOCUMENT)
    del previous["paths"]["/api/v1/sensor-history/chart"]
    logs = previous["paths"]["/api/v1/sensor-logs"]["get"]
    logs.pop("description")
    logs["parameters"] = [p for p in logs["parameters"] if p["name"] != "order"]
    next(p for p in logs["parameters"] if p["name"] == "continuation")["description"] = next(
        p["description"] for p in archived["paths"]["/api/v1/sensor-logs"]["get"]["parameters"]
        if p["name"] == "continuation"
    )
    del logs["responses"]["200"]["content"]["application/json"]["example"]["query"]["order"]
    schemas = previous["components"]["schemas"]
    for name in ("ChartPoint", "ChartQuery", "ChartResponse", "ChartSeries"):
        del schemas[name]
    del schemas["HistoryQuery"]["properties"]["order"]
    schemas["HistoryQuery"]["required"].remove("order")
    # Beyond the explicit 1.1.0 additions, preserve all archived wire content and examples.
    for key in ("paths", "components", "security", "x-baseline-delta", "x-abuse-policy"):
        assert archived[key] == previous[key]
