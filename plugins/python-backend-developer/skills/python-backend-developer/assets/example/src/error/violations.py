"""Turns pydantic's validation errors into `FieldViolation`s that name the field.

pydantic already reports every failure with a location and a type; what this adds is a stable
vocabulary and the removal of anything that echoes input. The `input` and `ctx` members of each
error are never read, and the messages for type mismatches are rewritten because pydantic's own
quote part of the offending value ("found `n` at 1").
"""

from collections.abc import Sequence
from typing import Any

from pydantic_core import ErrorDetails

from model.api.problem import FieldViolation

# Where a parameter came from is FastAPI's business, not the caller's: `#/amountCents`, not
# `#/body/amountCents`.
_SOURCES = frozenset({"body", "query", "path", "header", "cookie"})

_REQUIRED = frozenset({"missing", "missing_argument", "missing_keyword_only_argument"})
_UNKNOWN = frozenset({"extra_forbidden", "unexpected_keyword_argument"})

# pydantic type prefix -> the type a person would call it.
_EXPECTED = {
    "int": "integer",
    "float": "number",
    "decimal": "number",
    "bool": "boolean",
    "string": "string",
    "str": "string",
    "uuid": "UUID",
    "datetime": "RFC 3339 date-time",
    "date": "date",
    "time": "time",
    "enum": "one of the allowed values",
    "literal": "one of the allowed values",
    "list": "array",
    "dict": "object",
    "model": "object",
    "model_attributes": "object",
    "url": "URL",
}


def from_validation_errors(errors: Sequence[Any]) -> list[FieldViolation]:
    """FastAPI types `RequestValidationError.errors()` as `Sequence[Any]`; each is ErrorDetails."""
    found: list[FieldViolation] = []
    for raw in errors:
        error: ErrorDetails = raw
        path = [part for i, part in enumerate(error["loc"]) if not (i == 0 and part in _SOURCES)]
        code, message = _describe(error)
        found.append(
            FieldViolation(
                pointer="#" + "".join(f"/{_escape(str(part))}" for part in path),
                field=_dotted(path),
                code=code,
                message=message,
            )
        )
    return found


def is_malformed_json(errors: Sequence[Any]) -> bool:
    """A body that is not JSON at all has no fields to name; it is reported as malformed instead."""
    return any(error["type"] == "json_invalid" for error in errors)


def _describe(error: ErrorDetails) -> tuple[str, str]:
    kind = error["type"]
    if kind in _REQUIRED:
        return "Required", "is required"
    if kind in _UNKNOWN:
        return "Unknown", "is not a known property"
    expected = _expected_type(kind)
    if expected is not None:
        return "TypeMismatch", f"must be a valid {expected}"
    # A constraint (greater_than, string_too_short, ...). Its message quotes the limit, never the
    # input, so it is safe to pass through.
    return _pascal(kind), error["msg"]


def _expected_type(kind: str) -> str | None:
    for suffix in ("_parsing", "_type", "_from_datetime_parsing"):
        if kind.endswith(suffix):
            return _EXPECTED.get(kind.removesuffix(suffix), kind.removesuffix(suffix))
    if kind in {"enum", "literal_error"}:
        return _EXPECTED["enum"]
    return None


def _dotted(path: Sequence[int | str]) -> str:
    """`lines[2].quantity` - readable; the pointer is what is unambiguous."""
    out = ""
    for part in path:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else part)
    return out


def _escape(segment: str) -> str:
    return segment.replace("~", "~0").replace("/", "~1")


def _pascal(kind: str) -> str:
    return "".join(word.capitalize() for word in kind.split("_"))
