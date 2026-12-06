"""Settings for the Postgres connection pool."""

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """`DATABASE_*` environment variables.

    `url` has **no default**. A default here would silently win over the environment in a
    misconfigured deployment and point the service at the wrong database; a missing value must
    fail startup, naming the variable, instead.
    """

    model_config = SettingsConfigDict(env_prefix="DATABASE_", frozen=True, extra="ignore")

    url: PostgresDsn
    pool_size: int = Field(default=10, ge=1)
    max_overflow: int = Field(default=5, ge=0)
    # Seconds to wait for a pooled connection before failing the request.
    pool_timeout: float = Field(default=5.0, gt=0)
    echo: bool = False

    @field_validator("url")
    @classmethod
    def require_async_driver(cls, value: PostgresDsn) -> PostgresDsn:
        """The engine is async, so the driver must be too - asyncpg."""
        if value.scheme != "postgresql+asyncpg":
            msg = "must use the postgresql+asyncpg:// scheme"
            raise ValueError(msg)
        return value
