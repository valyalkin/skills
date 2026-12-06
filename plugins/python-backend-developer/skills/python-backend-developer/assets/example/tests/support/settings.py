"""The test configuration: built explicitly, never read from the environment.

`Settings` is constructed field by field, so a developer's shell (or a stray `DATABASE_URL`) cannot
leak into a test run, and the suite needs no variables set at all.
"""

from config.app import AppSettings
from config.auth import AuthSettings
from config.database import DatabaseSettings
from config.payment_gateway import PaymentGatewaySettings
from config.settings import Settings
from tests.support import tokens

# Never dialled by a unit test; the engine connects lazily and unit tests use no database.
UNUSED_DATABASE_URL = "postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"
UNUSED_GATEWAY_URL = "http://127.0.0.1:1"
# Unit tests serve the key set through a MockTransport; nothing listens here.
UNUSED_JWKS_URL = f"http://127.0.0.1:1{tokens.JWKS_PATH}"

# Short enough that a test of the timeout path is quick, long enough not to flake.
GATEWAY_READ_TIMEOUT_SECONDS = 0.5


def make_settings(
    database_url: str = UNUSED_DATABASE_URL,
    gateway_url: str = UNUSED_GATEWAY_URL,
    jwks_url: str = UNUSED_JWKS_URL,
) -> Settings:
    return Settings(
        app=AppSettings(name="invoices-test", log_level="WARNING", max_body_bytes=4096),
        auth=AuthSettings(
            issuer=tokens.ISSUER,  # type: ignore[arg-type]
            audience=tokens.AUDIENCE,
            jwks_url=jwks_url,  # type: ignore[arg-type]
            leeway_seconds=0,
            jwks_min_refresh_seconds=0,
            read_timeout=GATEWAY_READ_TIMEOUT_SECONDS,
        ),
        database=DatabaseSettings(url=database_url, pool_size=5, max_overflow=0),  # type: ignore[arg-type]
        payment_gateway=PaymentGatewaySettings(
            base_url=gateway_url,  # type: ignore[arg-type]
            connect_timeout=1.0,
            read_timeout=GATEWAY_READ_TIMEOUT_SECONDS,
        ),
    )
