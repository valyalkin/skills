"""The application factory and the process entry point.

Building the app reads no environment and opens no connection; the lifespan does that.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from config.logging import configure_logging
from config.settings import Settings
from controller.body_limit import BodyLimitMiddleware
from controller.dependencies import Resources
from controller.health import health_controller
from controller.invoice import invoice_controller
from controller.openapi import install_openapi
from error.handlers import UnhandledExceptionMiddleware, install_exception_handlers
from error.request_id import RequestIdMiddleware
from repository.database.engine import Database
from service.auth import jwks_client
from service.auth.jwks_client import JwksClient
from service.payment_gateway import payment_gateway_client


def create_app(settings: Settings | None = None) -> FastAPI:
    """`settings=None` reads the environment - production's path. Tests pass their own, and swap
    anything else through `app.dependency_overrides` (see `controller/dependencies.py`)."""
    settings = settings or Settings.load()
    configure_logging(settings.app.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database)
        gateway_http = payment_gateway_client.create_http_client(settings.payment_gateway)
        auth_http = jwks_client.create_http_client(settings.auth)
        app.state.resources = Resources(
            settings=settings,
            database=database,
            gateway_http=gateway_http,
            jwks=JwksClient(auth_http, settings.auth),
        )
        try:
            yield
        finally:
            await auth_http.aclose()
            await gateway_http.aclose()
            await database.dispose()

    docs = settings.app.docs_enabled
    app = FastAPI(
        title="Invoices",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
        # operationId = the handler's name (`create_invoice`), not FastAPI's path-derived default
        # (`create_invoice_api_v1_invoices_post`): generated clients name their methods after it.
        generate_unique_id_function=lambda route: route.name,
    )

    # Added last runs first: RequestIdMiddleware is outermost, so even the backstop's 500 carries
    # the X-Request-Id header and a real traceId.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.app.max_body_bytes)
    app.add_middleware(UnhandledExceptionMiddleware)
    app.add_middleware(RequestIdMiddleware)
    install_exception_handlers(app)

    app.include_router(invoice_controller.router)
    app.include_router(health_controller.router)
    install_openapi(app)
    return app


def run() -> None:
    """`make serve` / `python src/main.py`: the production process."""
    uvicorn.run(
        "main:create_app",
        factory=True,
        app_dir="src",
        host="0.0.0.0",  # noqa: S104 - inside a container, the pod network is the boundary
        port=8000,
        # Our logging config, not uvicorn's: one format, with the request id on every line.
        log_config=None,
        # X-Forwarded-* are trusted only from the addresses in FORWARDED_ALLOW_IPS (uvicorn reads
        # it; default 127.0.0.1). Set it to the ingress, never "*" on a pod reachable directly.
        proxy_headers=True,
        # Inside Kubernetes' default 30s grace period, so in-flight requests finish before SIGKILL.
        timeout_graceful_shutdown=20,
    )


if __name__ == "__main__":
    run()
