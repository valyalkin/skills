# Configuration

**pydantic-settings, one class per concern, one file per class**, all under `config/`. Nothing
else in the codebase reads the environment.

## One file per concern

```python
# config/database.py
class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DATABASE_", frozen=True, extra="ignore")

    url: PostgresDsn                                  # no default: DATABASE_URL is required
    pool_size: int = Field(default=10, ge=1)
    pool_timeout: float = Field(default=5.0, gt=0)

    @field_validator("url")
    @classmethod
    def require_async_driver(cls, value: PostgresDsn) -> PostgresDsn: ...   # postgresql+asyncpg only
```

| File | Class | Prefix |
| --- | --- | --- |
| `config/app.py` | `AppSettings` — name, log level, docs on/off, max body size | `APP_` |
| `config/auth.py` | `AuthSettings` — issuer, audience, JWKS url, leeway, key refresh, timeouts | `AUTH0_` |
| `config/database.py` | `DatabaseSettings` — url, pool | `DATABASE_` |
| `config/payment_gateway.py` | `PaymentGatewaySettings` — base url, timeouts | `PAYMENT_GATEWAY_` |
| `config/<upstream>.py` | one per outbound dependency | `<UPSTREAM>_` |

Rules:

- **`frozen=True`.** Configuration is read once; nothing mutates it under a running request.
- **`extra="ignore"`.** A container's environment is full of variables that are not ours.
- **Types and constraints do the validating**: `PostgresDsn`, `HttpUrl`, `Literal[...]` for
  enumerations, `Field(gt=0)` for timeouts. A bad value fails startup naming the variable.
- **Nothing environment-shaped has a default.** URLs, hosts, credentials: required. A default
  would silently win in a misconfigured deployment and point at the wrong place.
- **Operational tunables do have defaults, in the settings class**, which is the one place an
  operator reads (Python has no `application.yaml`). Every outbound timeout is an explicit field;
  never inherit a library's default.
- **Secrets as `SecretStr`**, so they do not print in a log or a repr.

## The aggregate

```python
# config/settings.py
class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)
    app: AppSettings
    auth: AuthSettings
    database: DatabaseSettings
    payment_gateway: PaymentGatewaySettings

    @classmethod
    def load(cls) -> Self:
        return cls(
            app=AppSettings(),
            auth=AuthSettings(),
            database=DatabaseSettings(),
            payment_gateway=PaymentGatewaySettings(),
        )
```

`create_app(settings: Settings | None = None)` — `None` means `Settings.load()`, production's path.
The lifespan passes them to what it builds (`Database`, the httpx clients, `JwksClient`) and
stores them on `Resources`. A handler that needs a value takes `SettingsDep`, which returns that
same instance. There is no module-level `settings = Settings()` singleton, and no
`lru_cache`'d `get_settings()` that reads the environment on first call. A singleton read at
import time is what makes a test suite depend on the shell it runs in.

## Tests have their own configuration

`tests/support/settings.py` constructs `Settings` field by field — the database URL from the
Postgres container, the gateway URL from the WireMock container, a short read timeout so the
timeout test is fast, a small body limit so the 413 test is cheap, and the test issuer and
audience with the JWKS url pointing at WireMock. Init arguments outrank the
environment, so a developer's `DATABASE_URL` cannot leak into a test run, and **the suite needs no
variable set, no `.env` file, and nothing installed but Docker**.

Unit tests get a database URL that is never dialled (`127.0.0.1:1`); the engine connects lazily.

## Local development

`make run` (`scripts/dev.py`) starts the tests' own containers, exports `DATABASE_URL` and
`PAYMENT_GATEWAY_BASE_URL` for them, runs the migrations, and starts uvicorn with reload. No
`.env` file to keep in sync, no fixed host port, nothing left running on exit. Without
`AUTH0_ISSUER` in the environment it also points `AUTH0_*` at a key set served by the same
WireMock and prints a token signed for it; with it, tokens come from that tenant.

## Kubernetes

Values arrive as environment variables from a ConfigMap (`DATABASE_POOL_SIZE`, `APP_LOG_LEVEL`)
and a Secret (`DATABASE_URL` — it holds the password). `AUTH0_ISSUER` and `AUTH0_AUDIENCE` are
not secrets: a resource server needs no client secret, only the tenant's public keys. Rules:

- **Secrets never in a ConfigMap, the repo, or a default.**
- A ConfigMap change does not restart pods; roll the deployment. Nothing reloads configuration.
- Same image in every environment; only the ConfigMap, the Secret and the replica count differ.
- Liveness `/health/live` (checks nothing — a database outage must not restart every pod),
  readiness `/health/ready` (pings the database, 503 problem if it cannot).
- Migrations run as a Job from the service's own image: `alembic upgrade head` (see
  `container.md`).
- Set `FORWARDED_ALLOW_IPS` to the ingress's addresses so `X-Forwarded-*` is trusted from it only.
