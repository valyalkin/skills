"""The OpenAPI contract: declaring error responses, and correcting what FastAPI generates.

FastAPI's defaults misdescribe two things, and a generated client would believe both:

- An extra response declared with `model=` is documented under the route's own media type,
  `application/json`. Problems are sent as `application/problem+json`, so the schema is moved there.
- Every endpoint with parameters is documented with a 422 `HTTPValidationError`. This service
  reports validation failures as a 400 problem, so that response and its schemas are removed.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from error.problem import PROBLEM_JSON
from model.api.problem import ProblemDetail

type ResponseSpec = dict[int | str, dict[str, Any]]


def problem_response(description: str) -> dict[str, Any]:
    """An error response for a route's `responses=`, documented as problem+json.

    FastAPI types `responses` as a plain dict; this is the one place that shape is built.
    """
    return {
        "model": ProblemDetail,
        "description": description,
        "content": {PROBLEM_JSON: {}},
    }


VALIDATION_FAILED = problem_response("The request is invalid; `errors` names each field")

_PROBLEM_REF = "#/components/schemas/ProblemDetail"
_FASTAPI_VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")


def install_openapi(app: FastAPI) -> None:
    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            document = get_openapi(
                title=app.title,
                version=app.version,
                routes=app.routes,
                # Relative, so the exported contract is identical on every machine.
                servers=[{"url": "/", "description": "This service"}],
            )
            app.openapi_schema = _correct(document)
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


def _correct(document: dict[str, Any]) -> dict[str, Any]:
    for path_item in document.get("paths", {}).values():
        for operation in path_item.values():
            responses: dict[str, Any] = operation.get("responses", {})
            if _is_fastapi_validation(responses.get("422")):
                del responses["422"]
            for response in responses.values():
                content: dict[str, Any] = response.get("content", {})
                json_body = content.get("application/json", {})
                if json_body.get("schema", {}).get("$ref") == _PROBLEM_REF:
                    content.pop("application/json")
                    content[PROBLEM_JSON] = {"schema": {"$ref": _PROBLEM_REF}}
    schemas: dict[str, Any] = document.get("components", {}).get("schemas", {})
    for name in _FASTAPI_VALIDATION_SCHEMAS:
        schemas.pop(name, None)
    return document


def _is_fastapi_validation(response: dict[str, Any] | None) -> bool:
    if response is None:
        return False
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    return bool(schema.get("$ref", "").endswith("/HTTPValidationError"))
