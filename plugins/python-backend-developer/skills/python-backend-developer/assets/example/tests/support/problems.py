"""Assertions every problem response must satisfy, whatever produced it."""

import httpx

from model.api.problem import ProblemDetail

LEAKS = ("Traceback", "sqlalchemy", "asyncpg", "SELECT", "pydantic", "hunter2", "secret", "File ")


def assert_problem(response: httpx.Response, status: int) -> ProblemDetail:
    """Status, content type, `type`, a real traceId equal to the header, and no leaks."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    problem = ProblemDetail.model_validate_json(response.content)
    assert problem.type == "about:blank"
    assert problem.status == status
    assert problem.trace_id != "unknown"
    assert problem.trace_id == response.headers["x-request-id"]
    for leak in LEAKS:
        assert leak.lower() not in response.text.lower(), f"{leak!r} leaked: {response.text}"
    return problem
