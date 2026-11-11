"""Cross-route contract checks; endpoint suites exercise individual admission boundaries."""
from jsonschema import Draft202012Validator, FormatChecker

from tests.auth_support import bearer, business_snapshot, login
from tests.contract.test_auth_api import DOCUMENT, validate_response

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
    node = resolve(document, node)
    if "anyOf" in node and len(node["anyOf"]) == 2:
        non_null = [item for item in node["anyOf"] if item != {"type": "null"}]
        if len(non_null) == 1:
            item = non_null[0]
            node = {**item, "type": [item["type"], "null"]}
    shape = {key: node[key] for key in (
        "type", "const", "format", "pattern", "minLength", "maxLength", "minimum",
        "maximum", "multipleOf", "minProperties", "additionalProperties",
    ) if key in node}
    if shape.get("format") == "password":  # An input-display annotation.
        del shape["format"]
    for key in ("required", "enum"):
        if key in node:
            shape[key] = sorted(node[key])
    if "allOf" in node:
        shape["allOf"] = [contract_shape(document, item) for item in node["allOf"]]
    if "items" in node:
        shape["items"] = contract_shape(document, node["items"])
    if "properties" in node:
        shape["properties"] = {name: contract_shape(document, prop)
                               for name, prop in node["properties"].items()}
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


def test_all_operations_match_reviewed_contract(auth_app):
    schema = auth_app.api.openapi()
    assert schema["paths"].keys() == DOCUMENT["paths"].keys()
    methods = set()
    for path, operations in DOCUMENT["paths"].items():
        assert schema["paths"][path].keys() == operations.keys()
        for method, op in operations.items():
            methods.add(method.upper())
            actual = schema["paths"][path][method]
            assert actual["operationId"] == op["operationId"]
            assert actual.get("security", schema.get("security")) == op.get("security", DOCUMENT["security"])
            def params(operation):
                return {(p["in"], p["name"]): (p.get("required", False), p["schema"])
                        for p in operation.get("parameters", [])}
            assert params(actual) == params(op)
            body = op.get("requestBody", {})
            generated_body = actual.get("requestBody", {})
            assert generated_body.get("required") == body.get("required")
            compare_media(body.get("content", {}), generated_body.get("content", {}), schema)
            assert actual["responses"].keys() == op["responses"].keys()
            for status, entry in op["responses"].items():
                expected = resolve(DOCUMENT, entry)
                response = actual["responses"][status]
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
