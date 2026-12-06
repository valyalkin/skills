from typing import Any

import pytest
from pydantic import BaseModel, Field, ValidationError

from error.violations import from_validation_errors, is_malformed_json
from model.api.base import ApiModel


class Line(ApiModel):
    quantity: int = Field(gt=0)


class Order(ApiModel):
    customer_name: str = Field(min_length=1)
    lines: list[Line]


def errors_for(model: type[BaseModel], payload: dict[str, Any]) -> list[Any]:
    with pytest.raises(ValidationError) as raised:
        model.model_validate(payload)
    # FastAPI prefixes body errors with ("body",); reproduce that so the stripping is exercised.
    return [{**error, "loc": ("body", *error["loc"])} for error in raised.value.errors()]


def test_a_missing_field_is_required_and_named_by_its_alias() -> None:
    (violation,) = from_validation_errors(errors_for(Order, {"lines": []}))
    assert violation.model_dump() == {
        "pointer": "#/customerName",
        "field": "customerName",
        "code": "Required",
        "message": "is required",
    }


def test_a_nested_array_element_gets_an_unambiguous_pointer() -> None:
    payload = {"customerName": "a", "lines": [{"quantity": 1}, {"quantity": 0}]}
    (violation,) = from_validation_errors(errors_for(Order, payload))
    assert (violation.pointer, violation.field, violation.code) == (
        "#/lines/1/quantity",
        "lines[1].quantity",
        "GreaterThan",
    )


def test_a_type_mismatch_never_echoes_the_value() -> None:
    payload = {"customerName": "a", "lines": [{"quantity": "SECRET-abc"}]}
    (violation,) = from_validation_errors(errors_for(Order, payload))
    assert violation.code == "TypeMismatch"
    assert violation.message == "must be a valid integer"
    assert "SECRET" not in violation.model_dump_json()


def test_pointer_segments_are_escaped_per_rfc_6901() -> None:
    error = {"type": "missing", "loc": ("body", "a/b", "c~d"), "msg": "Field required"}
    (violation,) = from_validation_errors([error])
    assert violation.pointer == "#/a~1b/c~0d"


@pytest.mark.parametrize(
    ("kind", "code", "message"),
    [
        ("extra_forbidden", "Unknown", "is not a known property"),
        ("uuid_parsing", "TypeMismatch", "must be a valid UUID"),
        ("enum", "TypeMismatch", "must be a valid one of the allowed values"),
        ("model_attributes_type", "TypeMismatch", "must be a valid object"),
        ("string_too_short", "StringTooShort", "String should have at least 1 character"),
    ],
)
def test_codes_are_a_stable_vocabulary(kind: str, code: str, message: str) -> None:
    error = {"type": kind, "loc": ("query", "x"), "msg": message}
    (violation,) = from_validation_errors([error])
    assert (violation.code, violation.message, violation.pointer) == (code, message, "#/x")


def test_malformed_json_is_recognised() -> None:
    assert is_malformed_json([{"type": "json_invalid", "loc": ("body", 1), "msg": "x"}])
    assert not is_malformed_json([{"type": "missing", "loc": ("body", "a"), "msg": "x"}])
