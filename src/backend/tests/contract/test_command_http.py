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


@pytest.mark.parametrize(
    "change",
    [
        {"source": "SECURITY"},
        {"user_id": str(uuid4())},
        {"role": "ADMIN"},
        {"confidence_score": 1},
        {"raw_text": "secret input"},
        {"suggestion_id": str(uuid4())},
        {"requested_state": "BLINK"},
        {"requested_state": "UNKNOWN"},
        {"requested_state": "toggle"},
        {"requested_state": True},
        {"requested_state": 90},
        {"device_id": " fan-01"},
        {"device_id": "fan-01\n"},
        {"device_id": "x" * 129},
        {"device_id": ""},
        {"client_request_id": "bad"},
        {"client_request_id": "{" + str(uuid4()) + "}"},
        {"client_request_id": uuid4().hex},
        {"client_request_id": " " + str(uuid4())},
        {"client_request_id": None},
    ],
)
def test_closed_command_request_rejects_untrusted_fields(
    dashboard, auth_client, db_engine, change
):
    headers = bearer(login(auth_client, "Nhà")["access_token"])
    response = auth_client.post(URL, headers=headers, json=body(**change))
    assert response.status_code == 422
    validate(response.json(), "Problem")
    assert "secret input" not in response.text
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0


@pytest.mark.parametrize("field", ["client_request_id", "device_id", "requested_state"])
def test_required_command_fields(dashboard, auth_client, field):
    headers = bearer(login(auth_client)["access_token"])
    value = body()
    del value[field]
    assert auth_client.post(URL, headers=headers, json=value).status_code == 422


def test_business_rejection_is_durable_safe_detail(dashboard, auth_client, db_engine):
    headers = bearer(login(auth_client, "Nhà")["access_token"])
    payload = body(client_request_id=str(uuid4()).upper())
    response = auth_client.post(URL, headers=headers, json=payload)
    assert response.status_code == 409
    validate(response.json(), "CommandProblem")
    assert response.json()["code"] == "GATEWAY_UNAVAILABLE"
    command_id = response.json()["cmd_id"]
    read = auth_client.get(URL + "/" + command_id, headers=headers)
    assert read.status_code == 200
    validate(read.json(), "Command")
    assert read.json()["client_request_id"] == payload["client_request_id"].lower()
    assert read.json()["executed_status"] == "REJECTED"
    assert (
        read.json()["accepted_at"] is None and read.json()["override_at_accept"] is None
    )
    retry = auth_client.post(URL, headers=headers, json=payload)
    assert retry.status_code == 409 and retry.json()["cmd_id"] == command_id
    conflict = auth_client.post(
        URL, headers=headers, json=payload | {"requested_state": "OFF"}
    )
    assert (
        conflict.status_code == 409 and conflict.json()["code"] == "REQUEST_ID_CONFLICT"
    )
    assert conflict.json()["cmd_id"] is None
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1
        assert (
            connection.scalar(
                text(
                    "SELECT last_accepted_sequence FROM device_controls WHERE device_id='fan-01'"
                )
            )
            == 0
        )


def test_auth_cors_no_store_before_parse(dashboard, auth_client):
    response = auth_client.post(
        URL, content="{broken", headers={"Origin": "http://localhost:5173"}
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["cache-control"] == "no-store"
    validate(response.json(), "Problem")


def test_device_delta_keeps_history_and_unknown_overlay(dashboard, auth_client):
    headers = bearer(login(auth_client)["access_token"])
    response = auth_client.get("/api/v1/devices", headers=headers)
    assert response.status_code == 200
    for device in response.json()["items"]:
        validate(device, "Device")
        assert (
            device["confirmed_state"] == "UNKNOWN"
            and device["last_updated_source"] is None
        )
        assert device["led_alert"] == (
            {
                "state": "UNKNOWN",
                "reasons": [],
                "source_revision": None,
                "observed_at": None,
                "valid_until": None,
            }
            if device["type"] == "LED"
            else None
        )
