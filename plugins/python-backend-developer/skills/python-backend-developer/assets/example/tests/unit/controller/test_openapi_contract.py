"""Exports `contracts/api.yaml` and fails if the document is not a complete contract.

The frontend generates its types from that file, so it is committed. CI regenerates it and fails
on a diff (`git diff --exit-code contracts/`), which catches a contract change nobody exported.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import FastAPI

from main import create_app
from tests.support.settings import make_settings

CONTRACT = Path(__file__).resolve().parents[3] / "contracts" / "api.yaml"
PROBLEM = "application/problem+json"


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    app: FastAPI = create_app(make_settings())
    return app.openapi()


def operations(document: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, operation)
        for path, item in document["paths"].items()
        for method, operation in item.items()
    ]


def test_export_the_contract(document: dict[str, Any]) -> None:
    CONTRACT.parent.mkdir(exist_ok=True)
    CONTRACT.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True))
    assert CONTRACT.stat().st_size > 0


def test_every_api_operation_declares_its_validation_problem(document: dict[str, Any]) -> None:
    for path, method, operation in operations(document):
        if path.startswith("/api/"):
            assert "400" in operation["responses"], f"{method.upper()} {path} has no 400"


def test_operations_on_one_invoice_declare_404(document: dict[str, Any]) -> None:
    for path, method, operation in operations(document):
        if "{id}" in path:
            assert "404" in operation["responses"], f"{method.upper()} {path} has no 404"


def test_problems_are_documented_as_problem_json(document: dict[str, Any]) -> None:
    for path, method, operation in operations(document):
        for status, response in operation["responses"].items():
            if int(status) >= 400:
                assert list(response["content"]) == [PROBLEM], f"{method} {path} {status}"


def test_fastapi_s_422_is_not_in_the_contract(document: dict[str, Any]) -> None:
    # Validation failures are a 400 problem here; FastAPI's default 422 would be a lie.
    assert "HTTPValidationError" not in document["components"]["schemas"]
    for path, method, operation in operations(document):
        for status, response in operation["responses"].items():
            assert "HTTPValidationError" not in str(response), f"{method} {path} {status}"


def test_the_server_is_relative_so_the_export_is_stable(document: dict[str, Any]) -> None:
    assert document["servers"] == [{"url": "/", "description": "This service"}]


def test_every_api_operation_requires_a_token(document: dict[str, Any]) -> None:
    """A route without a `Security` dependency is public. This is the test that notices."""
    for path, method, operation in operations(document):
        if path.startswith("/api/"):
            requirements = operation.get("security", [])
            assert any("auth0" in r for r in requirements), f"{method.upper()} {path} is public"
            assert {"401", "403"} <= set(operation["responses"]), f"{method.upper()} {path}"


def test_reads_need_the_read_scope_and_writes_the_write_scope(document: dict[str, Any]) -> None:
    for path, method, operation in operations(document):
        if path.startswith("/api/"):
            expected = ["invoices:read"] if method == "get" else ["invoices:write"]
            assert operation["security"] == [{"auth0": expected}], f"{method.upper()} {path}"


def test_the_probes_are_public(document: dict[str, Any]) -> None:
    for path, method, operation in operations(document):
        if path.startswith("/health/"):
            assert "security" not in operation, f"{method.upper()} {path}"
    assert document["components"]["securitySchemes"]["auth0"]["scheme"] == "bearer"
