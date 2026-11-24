"""Load the published HTTP artifact independently of runtime schema generation."""

import json
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
DOCUMENT = json.loads((CONTRACTS / "openapi.json").read_text(encoding="utf-8"))

# Explicit method/path/operationId inventory; additions require a contract decision.
OPERATIONS = {
    ("post", "/api/v1/auth/login"): "login",
    ("get", "/api/v1/auth/me"): "getCurrentUser",
    ("post", "/api/v1/auth/logout"): "logout",
    ("get", "/api/v1/users"): "listUsers",
    ("post", "/api/v1/users"): "createUser",
    ("patch", "/api/v1/users/{user_id}/role"): "changeUserRole",
    ("get", "/api/v1/system-settings"): "readSystemSettings",
    ("patch", "/api/v1/system-settings"): "patchSystemSettings",
    ("get", "/api/v1/gateways"): "listGateways",
    ("get", "/api/v1/devices"): "listDevices",
    ("get", "/api/v1/sensors/latest"): "readLatestSensors",
    ("get", "/api/v1/sensor-logs"): "listSensorLogs",
    ("get", "/api/v1/sensor-history/chart"): "readSensorHistoryChart",
    ("post", "/api/v1/commands"): "createCommand",
    ("get", "/api/v1/commands/{cmd_id}"): "getCommand",
    ("get", "/api/v1/command-logs"): "listCommandLogs",
    ("post", "/api/v1/voice-commands"): "createVoiceCommand",
    ("get", "/api/v1/suggestions"): "listSuggestions",
    ("post", "/api/v1/suggestions/{suggestion_id}/decision"): "decideSuggestion",
    ("get", "/api/v1/alerts"): "listAlerts",
}
