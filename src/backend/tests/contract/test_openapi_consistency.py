"""Cross-route contract checks; endpoint suites exercise individual admission boundaries."""
from jsonschema import Draft202012Validator, FormatChecker

from tests.auth_support import bearer, business_snapshot, login
from tests.contract.test_auth_api import DOCUMENT, validate_response
from tests.http_contract_support import OPERATIONS

ORIGIN = "http://localhost:5173"


def resolve(document, node):
    if "$ref" in node:
        target = document
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        return target
    return node


def contract_shape(document, node):
    """Compare wire constraints independently of component names and nullable syntax."""
    if isinstance(node, bool):
        return node
    if "$ref" in node:
        target = contract_shape(document, resolve(document, node))
        siblings = contract_shape(document, {k: v for k, v in node.items() if k != "$ref"})
        return {"allOf": [target, siblings]} if siblings else target
    annotations = {"title", "description", "example", "examples", "default", "writeOnly", "readOnly"}
    shape = {k: v for k, v in node.items() if k not in annotations and not k.startswith("x-")}
    if shape.get("format") == "password":
        del shape["format"]
    for key in ("properties", "patternProperties"):
        if key in shape:
            shape[key] = {name: contract_shape(document, field) for name, field in shape[key].items()}
    for key in ("items", "additionalProperties", "not", "contains", "if", "then", "else"):
        if key in shape:
            shape[key] = contract_shape(document, shape[key])
    for key in ("allOf", "anyOf", "oneOf"):
        if key in shape:
            shape[key] = sorted((contract_shape(document, item) for item in shape[key]), key=repr)
    # Normalize the two equivalent nullable spellings emitted by OpenAPI and Pydantic.
    members = shape.get("anyOf", [])
    if set(shape) == {"anyOf"} and len(members) == 2 and {"type": "null"} in members:
        value = next((m for m in members if m != {"type": "null"}), {})
        if isinstance(value, dict) and isinstance(value.get("type"), str):
            shape = dict(value, type=[value["type"], "null"])
            if "const" in shape:
                shape["enum"] = [shape.pop("const"), None]
            elif "enum" in shape:
                shape["enum"] = [*shape["enum"], None]
    for key in ("required", "enum", "type"):
        if isinstance(shape.get(key), list):
            shape[key] = sorted(shape[key], key=repr)
    return shape


def compare_media(expected, actual, generated):
    assert actual.keys() == expected.keys()
    for media, entry in expected.items():
        schema = actual[media]["schema"]
        assert contract_shape(DOCUMENT, entry["schema"]) == contract_shape(generated, schema)
        if "example" in entry:
            for doc, rules in [(DOCUMENT, entry["schema"]), (generated, schema)]:
                Draft202012Validator({**rules, "components": doc["components"]},
                                     format_checker=FormatChecker()).validate(entry["example"])


def test_all_operations_match_openapi_contract(auth_app):
    schema = auth_app.api.openapi()
    assert schema["info"]["version"] == DOCUMENT["info"]["version"] == "1.0.0"
    assert schema["x-status"] == DOCUMENT["x-status"] == "PUBLISHED"
    assert schema["openapi"] == DOCUMENT["openapi"] == "3.1.0"
    for document in (DOCUMENT, schema):
        assert {(method, path): op["operationId"]
                for path, ops in document["paths"].items()
                for method, op in ops.items()} == OPERATIONS
        assert len({op["operationId"] for ops in document["paths"].values()
                    for op in ops.values()}) == len(OPERATIONS) == 19
    assert schema["paths"].keys() == DOCUMENT["paths"].keys()
    methods = set()
    for path, operations in DOCUMENT["paths"].items():
        assert schema["paths"][path].keys() == operations.keys()
        for method, op in operations.items():
            methods.add(method.upper())
            actual = schema["paths"][path][method]
            assert actual["operationId"] == op["operationId"]
            assert actual.get("security", schema.get("security")) == op.get("security", DOCUMENT["security"])
            def params(document, operation):
                return {(p["in"], p["name"]): (
                    p.get("required", False), contract_shape(document, p["schema"]),
                    p["schema"].get("default"))
                        for p in operation.get("parameters", [])}
            assert params(schema, actual) == params(DOCUMENT, op)
            body = op.get("requestBody", {})
            generated_body = actual.get("requestBody", {})
            assert generated_body.get("required") == body.get("required")
            compare_media(body.get("content", {}), generated_body.get("content", {}), schema)
            assert actual["responses"].keys() == op["responses"].keys()
            for status, entry in op["responses"].items():
                expected = resolve(DOCUMENT, entry)
                response = actual["responses"][status]
                assert response.get("headers", {}).keys() == expected.get("headers", {}).keys()
                for header, policy in expected.get("headers", {}).items():
                    assert response["headers"][header]["schema"] == policy["schema"]
                compare_media(expected.get("content", {}), response.get("content", {}), schema)
    assert methods == set(auth_app.allow_methods)
    assert schema["components"]["securitySchemes"]["BearerSession"]["scheme"] == "bearer"


def test_cross_origin_errors_across_operations(auth_client, auth_app, accounts, db_engine, fake_clock, monkeypatch):
    token = login(auth_client, "Nhà")["access_token"]
    headers = {**bearer(token), "Origin": ORIGIN}
    def check(response, status, code):
        assert response.status_code == status
        assert response.json()["code"] == code
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert "retry-after" in response.headers["access-control-expose-headers"].lower().split(", ")
        assert "access-control-allow-credentials" not in response.headers
        validate_response(response, "Problem")

    check(auth_client.get("/api/v1/auth/me", headers={"Origin": ORIGIN}), 401, "SESSION_INVALID")
    check(auth_client.get("/api/v1/users", headers=headers), 403, "FORBIDDEN")
    # Advance past fixture admissions; exactly 300 fresh unauthenticated requests consume this IP.
    fake_clock.advance(monotonic_ns=60_000_000_000)
    before = business_snapshot(db_engine)
    for _ in range(300):
        assert auth_client.get("/api/v1/auth/me").status_code == 401
    def all_routes():
        for route, ops in DOCUMENT["paths"].items():
            for method in ops:
                yield auth_client.request(method, route.replace("{user_id}", accounts["home"]), headers=headers)
    counters = auth_app.state.abuse_control.snapshot()
    for response in all_routes():
        check(response, 429, "RATE_LIMITED")
        assert response.headers["retry-after"] == "60"
        assert response.headers["cache-control"] == "no-store"
    assert auth_app.state.abuse_control.snapshot() == counters
    fake_clock.advance(monotonic_ns=60_000_000_000)
    def fail(_):
        raise RuntimeError("Injected counter write failure")
    monkeypatch.setattr(auth_app.state.abuse_control, "_commit", fail)
    for response in all_routes():
        check(response, 503, "ABUSE_CONTROL_UNAVAILABLE")
    assert business_snapshot(db_engine) == before
