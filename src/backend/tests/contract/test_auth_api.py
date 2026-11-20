import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import func, select

from michan_backend.identity.models import AuthSession
from tests.auth_support import PASSWORD, bearer, login

DOCUMENT = json.loads((Path(__file__).resolve().parents[2] /
    "contracts/openapi.json").read_text(encoding="utf-8"))


def validate_response(response, schema):
    Draft202012Validator({"$ref": "#/components/schemas/" + schema,
                          "components": DOCUMENT["components"]},
                         format_checker=FormatChecker()).validate(response.json())


def test_login_me_logout_wire_contract(auth_client, accounts, db_engine):
    data = login(auth_client, "  mINH ")
    assert data["user"]["user_id"] == accounts["admin"]
    assert data["token_type"] == "bearer"
    response = auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"]))
    assert response.status_code == 200
    validate_response(response, "User")
    assert response.json() == data["user"]
    assert response.headers["cache-control"] == "no-store"
    response = auth_client.post("/api/v1/auth/logout", headers=bearer(data["access_token"]))
    assert response.status_code == 204 and response.content == b""
    assert response.headers["cache-control"] == "no-store"
    response = auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"]))
    assert response.status_code == 401
    assert response.json()["code"] == "SESSION_INVALID"
    assert response.headers["www-authenticate"] == "Bearer"
    validate_response(response, "Problem")


def test_login_response_schema_and_no_cookie(auth_client):
    response = auth_client.post("/api/v1/auth/login", json={"username": "Minh", "password": PASSWORD})
    assert response.status_code == 200
    validate_response(response, "LoginResponse")
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert "password" not in response.text and "token_hash" not in response.text
    # Bearer memory/reload contract: cookie-less fresh request is not authenticated.
    assert auth_client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize(("username", "password"), [("missing-user", PASSWORD), ("Minh", "bad-password")])
def test_bad_credentials_have_same_public_error(auth_client, db_engine, username, password):
    response = auth_client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 401 and response.json()["code"] == "INVALID_CREDENTIALS"
    assert response.json()["detail"] == "Invalid credentials."
    with db_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(AuthSession)) == 0


@pytest.mark.parametrize("body", [
    {}, {"username": "Minh"}, {"password": PASSWORD},
    {"username": "Minh", "password": PASSWORD, "sentinel-private": "secret"},
    {"username": [], "password": PASSWORD}, {"username": "Minh", "password": 12345678},
    {"username": "Minh", "password": "short"}, {"username": "x"*65, "password": PASSWORD},
    {"username": " ", "password": PASSWORD}, {"username": "A\x00B", "password": PASSWORD},
    [], None,
])
def test_invalid_login_is_422_without_session_or_input_echo(auth_client, db_engine, body):
    response = auth_client.post("/api/v1/auth/login", content=json.dumps(body),
                               headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "sentinel-private" not in response.text and PASSWORD not in response.text
    validate_response(response, "Problem")
    with db_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(AuthSession)) == 0


@pytest.mark.parametrize("body", [b'{"username":', b'NaN', b'\xff'])
def test_invalid_json(auth_client, body):
    response = auth_client.post("/api/v1/auth/login", content=body,
                               headers={"Content-Type": "application/json"})
    assert response.status_code == 400 and response.json()["code"] == "INVALID_JSON"


@pytest.mark.parametrize("header", [{}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer bad"},
                                   {"Authorization": "Bearer"}, {"Authorization": "Bearer a b"}])
def test_invalid_session_for_me_and_logout(auth_client, header):
    for path, method in [("/api/v1/auth/me", "get"), ("/api/v1/auth/logout", "post")]:
        response = getattr(auth_client, method)(path, headers=header)
        assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"


def test_no_public_registration_or_reset(auth_client):
    for path in ("/api/v1/auth/register", "/api/v1/auth/reset-password", "/api/v1/auth/bootstrap"):
        assert auth_client.post(path, json={}).status_code == 404

def test_generated_auth_openapi_documents_bearer_body_and_all_errors(auth_app):
    from openapi_spec_validator import validate
    generated = auth_app.api.openapi()
    validate(generated)
    assert generated["components"]["securitySchemes"]["BearerSession"]["scheme"] == "bearer"
    for path, operations in generated["paths"].items():
        for method, operation in operations.items():
            expected = DOCUMENT["paths"][path][method]
            assert set(operation["responses"]) == set(expected["responses"])
            assert operation["operationId"] == expected["operationId"]
            assert operation.get("security") == expected.get("security", DOCUMENT["security"])
            for status, response in operation["responses"].items():
                if int(status) >= 400:
                    assert "application/problem+json" in response["content"]
    body = generated["paths"]["/api/v1/auth/login"]["post"]["requestBody"]
    assert set(body["content"]) == {"application/json"}
    password = body["content"]["application/json"]["schema"]["properties"]["password"]
    assert password["minLength"] == 8 and password["maxLength"] == 128


def test_empty_login_body_is_missing_required(auth_client):
    response = auth_client.post("/api/v1/auth/login")
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"

def test_input_and_output_models_hide_secrets_in_repr():
    from datetime import UTC, datetime

    from michan_backend.identity.schemas import LoginRequest, LoginResponse
    request = LoginRequest(username="Minh", password=PASSWORD)
    assert PASSWORD not in repr(request)
    response = LoginResponse(access_token="sentinel-token-" + "x"*40, expires_at=datetime.now(UTC),
                             user={"user_id": "11111111-1111-4111-8111-111111111111",
                                       "username": "Minh", "role": "ADMIN", "created_at": datetime.now(UTC)})
    assert "sentinel-token" not in repr(response)
