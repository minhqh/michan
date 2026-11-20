"""A change to a wire constraint must be visible to the OpenAPI drift check."""
import pytest

from tests.contract.test_openapi_consistency import contract_shape


@pytest.mark.parametrize("keyword,value,changed", [
    ("type", "number", "integer"), ("const", 1, 2), ("enum", ["ON", "OFF"], ["ON"]),
    ("format", "uuid", "date-time"), ("pattern", "^a$", "a"), ("minLength", 1, 2),
    ("maxLength", 64, 65), ("minItems", 1, 0), ("maxItems", 1, 2),
    ("minimum", 0, 1), ("maximum", 5, 6), ("multipleOf", 0.1, 1),
    ("minProperties", 1, 2), ("additionalProperties", False, True),
    ("required", ["items"], []), ("properties", {"a": {"const": 1}}, {"a": {}}),
    ("items", {"type": "string"}, {"type": "number"}),
    ("type", ["number", "null"], "number"),
    ("anyOf", [{"type": "number"}, {"type": "null"}], [{"type": "number"}]),
    ("anyOf", [{"const": 1}, {"const": 2}], [{"const": 3}, {"const": 2}]),
    ("allOf", [{"minimum": 1}], [{"minimum": 2}]),
    ("oneOf", [{"const": 1}], [{"const": 2}]),
])
def test_changed_constraint(keyword, value, changed):
    def shape(rule):
        doc = {"components": {"schemas": {"Value": {keyword: rule}}}}
        return contract_shape(doc, {"properties": {"value": {"$ref": "#/components/schemas/Value"}}})
    assert shape(value) != shape(changed)


def test_nullable_spelling_preserves_constraints():
    typed = {"type": ["null", "string"], "enum": [None, "ON"]}
    union = {"anyOf": [{"type": "string", "const": "ON"}, {"type": "null"}]}
    assert contract_shape({}, union) == contract_shape({}, typed)
    assert contract_shape({}, dict(union, maxLength=1)) != contract_shape({}, typed)
