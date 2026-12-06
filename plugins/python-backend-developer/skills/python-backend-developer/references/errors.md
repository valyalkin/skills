# Errors

One rule: **every** error response is RFC 9457 `application/problem+json`, with `type: about:blank`,
a `traceId` equal to the `X-Request-Id` header, and a named field when a field is at fault.
Working code: `../assets/example/src/error/` — the exceptions and their handling, in one package
outside the layers.

## The exception tree

```python
type Scalar = str | int | float | bool | Decimal | UUID | datetime | date | Enum
type Details = Mapping[str, Scalar | Sequence[Scalar]]


class BusinessException(Exception):               # 400 - the caller can fix it
    status: ClassVar[HTTPStatus] = HTTPStatus.BAD_REQUEST
    def __init__(self, message: str, details: Details | None = None) -> None: ...
    def __init_subclass__(cls) -> None: ...        # TypeError unless status is 4xx

class NotFoundException(BusinessException):            status = HTTPStatus.NOT_FOUND
class DuplicateException(BusinessException):           status = HTTPStatus.CONFLICT
class UnprocessableEntityException(BusinessException): status = HTTPStatus.UNPROCESSABLE_ENTITY
class UnauthorizedException(BusinessException):        status = HTTPStatus.UNAUTHORIZED
class ForbiddenException(BusinessException):           status = HTTPStatus.FORBIDDEN

class SystemException(Exception):                 # 5xx - never the caller's fault
    def __init__(self, message: str, details: Details | None = None,
                 status: HTTPStatus = HTTPStatus.INTERNAL_SERVER_ERROR) -> None: ...  # ValueError unless 5xx
```

Same concept as the Kotlin skill: a message and an optional map, status fixed by type. Two
Python-specific improvements:

- **`Details` is typed.** mypy rejects `{"invoice": invoice_model}` — "scalars only" is enforced.
  A literal dict built separately must be annotated (`context: Details = {...}`), or mypy infers
  `dict[str, object]` and rejects it.
- **No `cause` parameter.** Use `raise ... from exc`; the handler logs the chained traceback.

A new 4xx is one subclass with a `status`; the `BusinessException` handler covers it by MRO.
`UnauthorizedException` has one handler of its own, which adds the `WWW-Authenticate` challenge a
401 must carry (see `auth.md`); raise it and `ForbiddenException` from the authentication code
only.

### `type` is always `about:blank`; `details` carries the specifics

The service defines no problem types. Every response says `"type": "about:blank"` — the value RFC
9457 reserves for exactly that — with `title` the status's reason phrase. So the `status` is the
category, and anything a client switches on goes in `details`, by convention `reason`, or in
`errors[].code` for a field:

```python
raise UnprocessableEntityException(
    f"Invoice {invoice_id} is already paid and cannot be cancelled",
    {"reason": "already-paid", "invoiceId": invoice_id, "status": invoice.status},
)
```

Keys are camelCase — they are wire format. Nothing secret, nothing the caller did not send.

### 5xx is the exception

`SystemException`'s message and details are logged, never returned. The response carries
`SAFE_SERVER_DETAIL` and no `details` member; a test asserts its absence on a 503.

**Only `service/` raises `BusinessException`.** Controllers never catch. Repositories raise their
own `DuplicateRecordError` / `StaleRecordError`, which the service translates — or the handler
maps generically if it did not.

## The handlers

`install_exception_handlers(app)` registers, via `app.add_exception_handler`:

| Exception | Status | Response |
| --- | --- | --- |
| `BusinessException` (+ subclasses) | its `status` | `detail` = message, `details` = map |
| `UnauthorizedException` | 401 | as above, plus `WWW-Authenticate: Bearer` (`error="invalid_token"` if one was sent) |
| `SystemException` | its `status` | safe detail; message, details, traceback logged |
| `RequestValidationError` | 400 | `errors` per field, or "not valid JSON" (no `errors`) for `json_invalid` |
| `starlette.exceptions.HTTPException` 404 | 404 | "No endpoint GET /x." |
| … 405 | 405 | `Allow` header kept |
| … 413 | 413 | raised by `BodyLimitMiddleware` |
| … 415 | 415 | raised by `require_json` |
| … other 4xx / 5xx | as raised | reason phrase only — the framework's `detail` text is discarded |
| `StaleRecordError` | 409 | "modified concurrently. Re-read it and retry." |
| `DuplicateRecordError` | 409 | constraint name logged, never returned |
| anything else | 500 | via the backstop middleware |

Register on **Starlette's** `HTTPException` — FastAPI's is a subclass, and the router raises
Starlette's. Overriding `RequestValidationError` replaces FastAPI's default 422 handler.

Logging: 4xx at WARNING without traceback, 5xx at ERROR with `exc_info`. The request id is on
every line through the logging filter.

## The backstop: not an `Exception` handler

`app.add_exception_handler(Exception, ...)` looks right and is wrong. Starlette installs a handler
for `Exception`/500 in `ServerErrorMiddleware`, **outside** every user middleware, so:

1. the response skips `RequestIdMiddleware` — no `X-Request-Id`;
2. the request-id contextvar was already reset — `traceId: "unknown"`;
3. Starlette re-raises after responding, so uvicorn logs the traceback a second time.

`UnhandledExceptionMiddleware` (pure ASGI) catches instead, registered so it sits **inside**
`RequestIdMiddleware`:

```python
app.add_middleware(BodyLimitMiddleware, max_bytes=...)
app.add_middleware(UnhandledExceptionMiddleware)
app.add_middleware(RequestIdMiddleware)        # added last = outermost
```

If the response already started (a streaming body failing midway), it logs and re-raises — there
is no status left to correct.

Never write middleware with `BaseHTTPMiddleware`: it runs the endpoint in another task, and
contextvars set in it are invisible to the handler.

## Naming the field

`error/violations.py` maps each pydantic error (`type`, `loc`, `msg`) to
`FieldViolation(pointer, field, code, message)`:

- **pointer** — RFC 6901, the location minus FastAPI's source prefix (`body`/`query`/`path`/
  `header`): `("body", "lines", 2, "quantity")` → `#/lines/2/quantity`. `~` and `/` escaped.
- **field** — `lines[2].quantity`; readable, while the pointer is unambiguous.
- **code** — stable: `Required` (missing), `Unknown` (extra_forbidden), `TypeMismatch` (any
  `*_parsing`, `*_type`, `enum`, `literal_error`), otherwise the pydantic type in PascalCase
  (`GreaterThan`, `LessThanEqual`, `StringTooShort`).
- **message** — for `TypeMismatch`, rewritten to "must be a valid UUID": pydantic's own text
  quotes part of the input. Constraint messages quote only the limit and pass through.
- `input` and `ctx` are never read. No rejected value, anywhere.

Locations use the **alias**, so the pointer names `amountCents`, the field the caller sent.

| Request | Answer |
| --- | --- |
| `{"amountCents": -1}` | `#/amountCents`, `GreaterThan` |
| `{}` | one `Required` per missing field, by name |
| `{"amountCents": "abc"}` | `TypeMismatch`, "must be a valid integer"; `abc` never echoed |
| `{"discountPct": 10, ...}` | accepted — unknown properties are ignored |
| `{not json` | 400, "not valid JSON", no `errors`, parser message withheld |
| `/invoices/not-a-uuid` | `#/id`, `TypeMismatch` |
| `?status=LOST&size=0` | `status: TypeMismatch`, `size: GreaterThanEqual` |
| missing `X-Tenant` header | `x-tenant: Required` |

## Keeping the guarantee

`tests/unit/error/test_error_contract.py` drives one real request per shape through the
**offline app** — the real `create_app`, plus `tests/support/failures.py` routes, with a database
URL that is never dialled — and asserts with `assert_problem`: status, content type, `type: about:blank`,
`traceId == X-Request-Id`, and the absence of `Traceback`, `sqlalchemy`, `asyncpg`, `SELECT`,
`pydantic` and planted secrets. It runs in a fraction of a second, without Docker.

The database-dependent shapes (404 from a real lookup, 409 from the unique index, 422, 503 from
WireMock) are in `tests/integration/test_invoice_api.py`.
