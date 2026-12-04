"""The composition root: every object a request needs is provided here, through `Depends`.

Process-wide resources (pools, clients, the signing-key cache) are created once by the lifespan in
`main.py` and kept on `app.state`. Everything else is built per request from them, one provider
per object, each with an `Annotated` alias. Consequences worth keeping:

- A handler or another provider declares exactly what it uses (`DatabaseDep`, `ClockDep`), and
  nothing reaches into `app.state` or constructs its own collaborators.
- A test replaces any single object with `app.dependency_overrides[provider]` - the clock, the
  token verifier - without monkeypatching and without a parameter on `create_app` per seam.
- FastAPI caches a provider's result for the duration of one request, so two dependents asking
  for `unit_of_work` share one session and one transaction.

What cannot be injected - middleware, exception handlers, the lifespan itself - is wired in
`main.py` and takes its configuration as constructor arguments.
"""

from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException

from config.settings import Settings
from repository.database.engine import Database
from repository.database.unit_of_work import UnitOfWork
from service.auth.jwks_client import JwksClient
from service.auth.token_verifier import TokenVerifier
from service.clock import Clock, SystemClock
from service.payment_gateway.payment_gateway_client import PaymentGatewayClient


class Resources(BaseModel):
    """Everything that lives as long as the process does."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    settings: Settings
    database: Database
    gateway_http: httpx.AsyncClient
    jwks: JwksClient


def resources(request: Request) -> Resources:
    found = getattr(request.app.state, "resources", None)
    if not isinstance(found, Resources):
        msg = "Resources are created by the lifespan; was the app started without it?"
        raise TypeError(msg)
    return found


ResourcesDep = Annotated[Resources, Depends(resources)]


def settings(resources: ResourcesDep) -> Settings:
    return resources.settings


def database(resources: ResourcesDep) -> Database:
    return resources.database


def clock() -> Clock:
    return SystemClock()


SettingsDep = Annotated[Settings, Depends(settings)]
DatabaseDep = Annotated[Database, Depends(database)]
ClockDep = Annotated[Clock, Depends(clock)]


async def unit_of_work(database: DatabaseDep) -> AsyncIterator[UnitOfWork]:
    """One session per request. Leaving the `async with` rolls back anything not committed."""
    async with database.unit_of_work() as uow:
        yield uow


def payment_gateway(resources: ResourcesDep) -> PaymentGatewayClient:
    return PaymentGatewayClient(resources.gateway_http)


def token_verifier(resources: ResourcesDep, settings: SettingsDep) -> TokenVerifier:
    return TokenVerifier(resources.jwks, settings.auth)


UnitOfWorkDep = Annotated[UnitOfWork, Depends(unit_of_work)]
PaymentGatewayDep = Annotated[PaymentGatewayClient, Depends(payment_gateway)]
TokenVerifierDep = Annotated[TokenVerifier, Depends(token_verifier)]


def require_json(request: Request) -> None:
    """415 for a body that is not JSON. FastAPI would otherwise try to validate the raw bytes and
    answer with a confusing 400 about the body not being an object."""
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not media_type.endswith("+json"):
        raise HTTPException(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
