"""Bad configuration fails at startup, naming the variable - not on the first request."""

import pytest
from pydantic import ValidationError

from config.app import AppSettings
from config.auth import AuthSettings
from config.database import DatabaseSettings
from config.payment_gateway import PaymentGatewaySettings
from config.settings import Settings

URL = "postgresql+asyncpg://user:pass@db:5432/invoices"


def test_each_concern_reads_its_own_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DATABASE_POOL_SIZE", "3")
    monkeypatch.setenv("PAYMENT_GATEWAY_BASE_URL", "https://payments.example.com")
    monkeypatch.setenv("PAYMENT_GATEWAY_READ_TIMEOUT", "1.5")
    monkeypatch.setenv("APP_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("AUTH0_ISSUER", "https://tenant.eu.auth0.com/")
    monkeypatch.setenv("AUTH0_AUDIENCE", "https://api.example.com")

    settings = Settings.load()

    assert str(settings.database.url) == URL
    assert settings.database.pool_size == 3
    assert settings.payment_gateway.read_timeout == 1.5
    assert settings.app.log_level == "DEBUG"
    assert settings.auth.audience == "https://api.example.com"


def test_the_key_set_url_is_derived_from_the_issuer() -> None:
    # Without the trailing slash too: pydantic adds it, and Auth0's `iss` has it.
    settings = AuthSettings(issuer="https://tenant.eu.auth0.com", audience="api")  # type: ignore[arg-type]

    assert str(settings.issuer) == "https://tenant.eu.auth0.com/"
    assert settings.jwks_endpoint == "https://tenant.eu.auth0.com/.well-known/jwks.json"


def test_a_missing_audience_fails_naming_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTH0_AUDIENCE", raising=False)

    with pytest.raises(ValidationError, match="audience"):
        AuthSettings(issuer="https://tenant.eu.auth0.com/")  # type: ignore[arg-type]


def test_a_missing_database_url_fails_naming_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError, match="url"):
        DatabaseSettings()


def test_a_sync_driver_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"postgresql\+asyncpg"):
        DatabaseSettings(url="postgresql://user:pass@db/invoices")  # type: ignore[arg-type]


def test_a_nonsense_timeout_is_refused() -> None:
    with pytest.raises(ValidationError, match="read_timeout"):
        PaymentGatewaySettings(base_url="https://x.example", read_timeout=0)  # type: ignore[arg-type]


def test_an_unknown_log_level_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError, match="log_level"):
        AppSettings()


def test_settings_are_immutable() -> None:
    settings = AppSettings()
    with pytest.raises(ValidationError, match="frozen"):
        settings.name = "other"  # type: ignore[misc]
