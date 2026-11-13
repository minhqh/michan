from tests.auth_support import bearer

PATH = "/api/v1/system-settings"
DEFAULTS = {"automation_mode": "Suggest", "temperature_threshold": 32, "away_mode": False,
                "confirm_override_enabled": True, "max_sensor_age_seconds": 30, "suggestion_ttl_seconds": 60}
CHANGES = {"automation_mode": "Auto", "temperature_threshold": 33.5, "away_mode": True,
               "confirm_override_enabled": False, "max_sensor_age_seconds": 45, "suggestion_ttl_seconds": 90}


def get_settings(client, token):
    response = client.get(PATH, headers=bearer(token))
    assert response.status_code == 200, response.text
    return response.json()


def patch(client, token, **values):
    return client.patch(PATH, headers=bearer(token), json=values)
