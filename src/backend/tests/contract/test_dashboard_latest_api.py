import json
from decimal import Decimal

import pytest

from tests.auth_support import bearer, login
from tests.dashboard_support import event


def test_exact_numbers_sources_and_errors(auth_client, dashboard, fake_clock):
    dashboard.ingest(
        event(
            fake_clock,
            measurements={"temperature": Decimal("25.12345678901234567890123456789")},
        )
    )
    response = auth_client.get(
        "/api/v1/sensors/latest", headers=bearer(login(auth_client)["access_token"])
    )
    assert response.status_code == 200
    body = json.loads(response.text, parse_float=Decimal)
    values = body["items"][0]["quantities"]
    assert values["temperature"]["value"] == Decimal("25.12345678901234567890123456789")
    assert (
        values["humidity"]["source"] is None
        and values["humidity"]["error"]["reason"] == "MISSING"
    )
    assert (
        values["light"]["value"] is None
        and values["light"]["quality"] == "NOT_APPLICABLE"
    )
    assert body["evaluated_at"] == fake_clock.utcnow().isoformat().replace(
        "+00:00", "Z"
    )


@pytest.mark.parametrize("username", ["Minh", "Nhà"])
def test_latest_empty_filter_and_no_sample(auth_client, dashboard, username):
    headers = bearer(login(auth_client, username)["access_token"])
    response = auth_client.get("/api/v1/sensors/latest", headers=headers)
    assert response.status_code == 200
    assert all(
        q["value"] is None and q["source"] is None
        for s in response.json()["items"]
        for q in s["quantities"].values()
    )
    assert (
        auth_client.get(
            "/api/v1/sensors/latest?sensor_id=absent", headers=headers
        ).json()["items"]
        == []
    )
    assert (
        auth_client.get(
            "/api/v1/sensors/latest?sensor_id=", headers=headers
        ).status_code
        == 422
    )
    assert (
        auth_client.get(
            "/api/v1/sensors/latest?sensor_id=a&sensor_id=b", headers=headers
        ).status_code
        == 422
    )
