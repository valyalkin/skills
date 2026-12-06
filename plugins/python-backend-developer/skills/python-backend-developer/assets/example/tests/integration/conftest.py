"""One Postgres and one WireMock for the whole integration suite, on random ports.

The containers start once per session (not per test, not per module) and the schema is created by
the real Alembic migrations. Each test starts from empty tables and no stubs, so no test depends
on another's leftovers.
"""

from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

from controller.dependencies import Resources, clock
from main import create_app
from repository.database.engine import Database
from tests.support import containers, migrations, tokens
from tests.support.clock import FixedClock
from tests.support.settings import make_settings
from tests.support.wiremock import RequestPattern, ResponseDefinition, WireMock


@pytest.fixture(scope="session")
def postgres_container() -> Iterator[PostgresContainer]:
    with containers.postgres() as container:
        yield container


@pytest.fixture(scope="session")
def wiremock_container() -> Iterator[DockerContainer]:
    with containers.wiremock() as container:
        yield container


@pytest.fixture(scope="session")
async def wiremock(wiremock_container: DockerContainer) -> AsyncIterator[WireMock]:
    client = WireMock(containers.wiremock_url(wiremock_container))
    yield client
    await client.close()


@pytest.fixture(scope="session")
async def app(postgres_container: PostgresContainer, wiremock: WireMock) -> AsyncIterator[FastAPI]:
    settings = make_settings(
        database_url=containers.postgres_url(postgres_container),
        gateway_url=wiremock.base_url,
        jwks_url=f"{wiremock.base_url}{tokens.JWKS_PATH}",
    )
    app = create_app(settings)
    app.dependency_overrides[clock] = FixedClock
    async with LifespanManager(app):
        await migrations.upgrade(engine_of(app))
        yield app


@pytest.fixture(scope="session")
def engine(app: FastAPI) -> AsyncEngine:
    return engine_of(app)


@pytest.fixture(scope="session")
def database(app: FastAPI) -> Database:
    resources = app.state.resources
    assert isinstance(resources, Resources)
    return resources.database


@pytest.fixture(autouse=True)
async def clean_state(engine: AsyncEngine, wiremock: WireMock) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE invoices"))
    await wiremock.reset()
    # Auth0's key set, served the way Auth0 serves it. The app caches it after the first fetch.
    await wiremock.stub(
        RequestPattern(method="GET", url_path=tokens.JWKS_PATH),
        ResponseDefinition(
            body=tokens.key_set().model_dump_json(exclude_none=True),
            headers={"Content-Type": "application/json"},
        ),
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Authenticated with every scope, as the frontend's server-side calls would be."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=tokens.bearer(tokens.token())
    ) as client:
        yield client


def engine_of(app: FastAPI) -> AsyncEngine:
    resources = app.state.resources
    assert isinstance(resources, Resources)
    return resources.database.engine
