"""Six exact intent mappings verified through public admission/persisted output."""

import pytest
from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body


@pytest.mark.parametrize(
    "device,state,intent",
    [
        ("fan-01", "ON", "TURN_ON_FAN"),
        ("fan-01", "OFF", "TURN_OFF_FAN"),
        ("led-01", "ON", "TURN_ON_LIGHT"),
        ("led-01", "OFF", "TURN_OFF_LIGHT"),
        ("servo-01", "OPEN", "OPEN_DOOR"),
        ("servo-01", "CLOSED", "CLOSE_DOOR"),
    ],
)
def test_absolute_intent_mapping(
    dashboard, auth_client, db_engine, device, state, intent
):
    response = auth_client.post(
        URL,
        headers=bearer(login(auth_client)["access_token"]),
        json=body(device_id=device, requested_state=state),
    )
    assert response.status_code == 409, (
        "Valid target must reach business readiness check"
    )
    with db_engine.connect() as connection:
        row = connection.execute(text("SELECT * FROM commands")).mappings().one()
        assert row["intent"] == intent and row["requested_state"] == state
        assert (
            row["command_source"] == "UI_BUTTON" and row["recognition_source"] == "NONE"
        )
        assert all(
            row[k] is None for k in ("confidence_score", "raw_text", "suggestion_id")
        )


@pytest.mark.parametrize(
    "device,state,status",
    [
        ("fan-01", "OPEN", 422),
        ("servo-01", "ON", 422),
        ("led-01", "CLOSED", 422),
        ("dht-01", "ON", 404),
        ("FAN-01", "ON", 404),
    ],
)
def test_wrong_pair_or_non_device_has_no_identity(
    dashboard, auth_client, db_engine, device, state, status
):
    response = auth_client.post(
        URL,
        headers=bearer(login(auth_client)["access_token"]),
        json=body(device_id=device, requested_state=state),
    )
    assert response.status_code == status
    if status == 404:
        assert response.json()["code"] == "DEVICE_NOT_FOUND"
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0
