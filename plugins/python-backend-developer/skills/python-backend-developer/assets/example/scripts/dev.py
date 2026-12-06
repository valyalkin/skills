"""Run the service locally with its dependencies in containers: `make run`.

Starts Postgres and a WireMock standing in for the payment gateway (the same images the tests use),
applies the migrations, and runs uvicorn with reload. Every port is random except the service's
own, so this can run beside the test suite or another service. Ctrl-C stops the containers.

Auth: with `AUTH0_ISSUER` and `AUTH0_AUDIENCE` set, tokens are validated against that tenant.
Without them the same WireMock serves a locally generated key set, and a token signed with it is
printed - paste it into /docs (Authorize) or send it as `Authorization: Bearer ...`.
"""

import asyncio
import os

# Before testcontainers is imported - see tests/conftest.py for why.
os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")

import uvicorn
from alembic import command
from alembic.config import Config

from tests.support import containers, tokens
from tests.support.wiremock import RequestPattern, ResponseDefinition, WireMock

PORT = int(os.environ.get("PORT", "8000"))


async def stub_upstreams(base_url: str, *, local_auth: bool) -> None:
    wiremock = WireMock(base_url)
    await wiremock.stub(
        RequestPattern(method="POST", url_path="/charges"),
        ResponseDefinition(json_body={"chargeId": "ch_local"}),
    )
    if local_auth:
        await wiremock.stub(
            RequestPattern(method="GET", url_path=tokens.JWKS_PATH),
            ResponseDefinition(body=tokens.key_set().model_dump_json(exclude_none=True)),
        )
    await wiremock.close()


def main() -> None:
    with containers.postgres() as postgres, containers.wiremock() as gateway:
        os.environ["DATABASE_URL"] = containers.postgres_url(postgres)
        os.environ["PAYMENT_GATEWAY_BASE_URL"] = containers.wiremock_url(gateway)
        os.environ.setdefault("APP_LOG_LEVEL", "DEBUG")
        local_auth = "AUTH0_ISSUER" not in os.environ
        if local_auth:
            os.environ["AUTH0_ISSUER"] = tokens.ISSUER
            os.environ["AUTH0_AUDIENCE"] = tokens.AUDIENCE
            os.environ["AUTH0_JWKS_URL"] = os.environ["PAYMENT_GATEWAY_BASE_URL"] + tokens.JWKS_PATH

        asyncio.run(stub_upstreams(os.environ["PAYMENT_GATEWAY_BASE_URL"], local_auth=local_auth))
        command.upgrade(Config("alembic.ini"), "head")

        print(f"Postgres  {os.environ['DATABASE_URL']}")
        print(f"Gateway   {os.environ['PAYMENT_GATEWAY_BASE_URL']} (WireMock, /charges stubbed)")
        print(f"Service   http://localhost:{PORT}/docs")
        if local_auth:
            print(f"Token     {tokens.token(expires_in=8 * 3600)}  (local key set, 8h, all scopes)")
        else:
            print(f"Auth0     {os.environ['AUTH0_ISSUER']}")
        # The reloader's worker processes inherit this environment, settings included.
        uvicorn.run(
            "main:create_app",
            factory=True,
            port=PORT,
            reload=True,
            reload_dirs=["src"],
            app_dir="src",
            log_config=None,
        )


if __name__ == "__main__":
    main()
