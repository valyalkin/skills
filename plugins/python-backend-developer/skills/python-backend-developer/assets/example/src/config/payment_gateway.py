"""Settings for the outbound payment gateway client."""

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class PaymentGatewaySettings(BaseSettings):
    """`PAYMENT_GATEWAY_*` environment variables.

    Every outbound client gets explicit timeouts. httpx defaults to 5 seconds for everything,
    which is a decision nobody made; here they are declared where an operator can see them.
    """

    model_config = SettingsConfigDict(env_prefix="PAYMENT_GATEWAY_", frozen=True, extra="ignore")

    base_url: HttpUrl
    connect_timeout: float = Field(default=2.0, gt=0)
    read_timeout: float = Field(default=5.0, gt=0)
