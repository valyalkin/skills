"""The aggregate of every settings file, built once at startup and passed down explicitly."""

from typing import Self

from pydantic import BaseModel, ConfigDict

from config.app import AppSettings
from config.auth import AuthSettings
from config.database import DatabaseSettings
from config.payment_gateway import PaymentGatewaySettings


class Settings(BaseModel):
    """One field per concern; each concern is its own `BaseSettings` with its own env prefix.

    This class reads nothing itself. [load] reads the environment; tests construct it directly
    from their containers, which is what lets the suite run without any variable set.
    """

    model_config = ConfigDict(frozen=True)

    app: AppSettings
    auth: AuthSettings
    database: DatabaseSettings
    payment_gateway: PaymentGatewaySettings

    @classmethod
    def load(cls) -> Self:
        """Read every concern from the environment. Fails at startup, naming the variable."""
        return cls(
            app=AppSettings(),
            auth=AuthSettings(),
            database=DatabaseSettings(),  # read from the environment
            payment_gateway=PaymentGatewaySettings(),
        )
