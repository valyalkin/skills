"""The suite's only external dependencies, started by testcontainers on random ports.

Nothing needs to be installed or running except Docker, and no fixed host port is ever bound, so
two suites - or this suite and `scripts/dev.py` - can run side by side.
"""

from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy

# Same major version as production. Never SQLite and never an in-memory stand-in: they accept SQL
# Postgres rejects and cannot run these migrations (partial indexes, CHECKs, timestamptz).
POSTGRES_IMAGE = "postgres:18-alpine"
WIREMOCK_IMAGE = "wiremock/wiremock:3.13.1"
WIREMOCK_PORT = 8080


def postgres() -> PostgresContainer:
    return PostgresContainer(POSTGRES_IMAGE, driver="asyncpg")


def wiremock() -> DockerContainer:
    return (
        DockerContainer(WIREMOCK_IMAGE)
        .with_exposed_ports(WIREMOCK_PORT)
        .with_command("--disable-banner")
        .waiting_for(HttpWaitStrategy(WIREMOCK_PORT, "/__admin/health").for_status_code(200))
    )


def postgres_url(container: PostgresContainer) -> str:
    return str(container.get_connection_url())


def wiremock_url(container: DockerContainer) -> str:
    host = container.get_container_host_ip()
    port = container.get_exposed_port(WIREMOCK_PORT)
    return f"http://{host}:{port}"
