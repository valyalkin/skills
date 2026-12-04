"""Settings that describe the service itself, rather than anything it talks to."""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class AppSettings(BaseSettings):
    """`APP_*` environment variables.

    `frozen` because configuration is read once at startup and must not change under a running
    request. `extra="ignore"` because the environment of a container holds plenty of variables
    that are not ours.
    """

    model_config = SettingsConfigDict(env_prefix="APP_", frozen=True, extra="ignore")

    name: str = Field(default="invoices", min_length=1)
    log_level: LogLevel = "INFO"
    # Serve /docs and /openapi.json. On by default: the contract is public, like the Kotlin
    # service's /v3/api-docs. Turn it off if the deployment is internet-facing and must not be.
    docs_enabled: bool = True
    # Requests with a larger body get a 413 problem before any handler reads them.
    max_body_bytes: int = Field(default=1_048_576, gt=0)
