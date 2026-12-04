"""Shared fixtures. Unit tests need nothing installed; integration tests need only Docker.

Everything under `tests/integration/` is marked `integration` automatically, so
`uv run pytest -m "not integration"` is the no-Docker run.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from controller.dependencies import clock, token_verifier
from main import create_app
from tests.support import failures, tokens
from tests.support.auth0 import FakeAuth0
from tests.support.clock import FixedClock
from tests.support.settings import make_settings

INTEGRATION_DIR = Path(__file__).parent / "integration"

# testcontainers' reaper (Ryuk) bind-mounts the Docker socket. On Docker Desktop for macOS the
# client's socket is ~/.docker/run/docker.sock, a path that does not exist inside the Docker VM,
# and the mount fails. The socket *inside* the VM is /var/run/docker.sock on Docker Desktop,
# Colima and a Linux CI runner alike. setdefault, so an explicit override still wins. Must be set
# before testcontainers is imported: it reads its configuration at import time.
os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def auth0() -> FakeAuth0:
    return FakeAuth0()


@pytest.fixture(scope="session")
async def offline_app(auth0: FakeAuth0) -> AsyncIterator[FastAPI]:
    """The real application with the failure routes added and no reachable database.

    The engine connects lazily, so every path that fails before touching Postgres - validation,
    routing, content type, authentication, the exception handlers themselves - is testable here
    without Docker. Two dependencies are overridden, and nothing else: the clock, and the
    verifier's HTTP client, which reaches a local key set instead of Auth0.
    """
    settings = make_settings()
    app = create_app(settings)
    app.include_router(failures.router)
    async with auth0.http_client() as auth_http, LifespanManager(app):
        verifier = auth0.verifier(auth_http, settings.auth)
        app.dependency_overrides[clock] = FixedClock
        app.dependency_overrides[token_verifier] = lambda: verifier
        yield app


@pytest.fixture
async def offline_client(offline_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Authenticated with every scope. Tests of authentication itself override the header."""
    # raise_app_exceptions stays True: anything escaping the backstop fails the test loudly.
    transport = httpx.ASGITransport(app=offline_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=tokens.bearer(tokens.token())
    ) as client:
        yield client


@pytest.fixture
async def anonymous_client(offline_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=offline_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
