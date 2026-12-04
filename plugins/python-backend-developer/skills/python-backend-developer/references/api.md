# Routers, wire models and the published contract

## Routers are thin and async

```python
router = APIRouter(prefix="/api/v1/invoices", tags=["Invoices"], responses={400: VALIDATION_FAILED})

InvoiceId = Annotated[UUID, Path(alias="id", description="The invoice id")]

@router.post(
    "",
    summary="Raise an invoice",
    status_code=HTTPStatus.CREATED,
    dependencies=[CanWrite, Depends(require_json)],
    responses={409: problem_response("A pending invoice already exists "
                                     "(details.reason: pending-invoice-exists)")},
)
async def create_invoice(
    request: CreateInvoiceRequest, invoices: InvoiceServiceDep, response: Response
) -> InvoiceResponse:
    created = InvoiceResponse.from_model(await invoices.create(request.to_command()))
    response.headers["Location"] = f"{BASE_PATH}/{created.id}"
    return created
```

- **`async def` always.** A sync `def` handler runs in a threadpool — fine for FastAPI, wrong
  for this codebase, where everything below is async.
- **The return annotation is the response model.** No `response_model=`; the annotation is
  checked by mypy and used by FastAPI.
- **Status in the decorator** (`status_code=`). 204 handlers return `None`.
- A 201 sets `Location` through the injected `Response`. That is idiomatic FastAPI; there is no
  `ResponseEntity` debate here.
- **No `try`, no rules, no `HTTPException` for a business outcome.** Map, call, map.
- Path parameters are `{id}` on the wire (the Kotlin contract) and `invoice_id` in Python, via
  `Path(alias="id")`. ruff's `FAST003` cannot see the alias and is ignored for `controller/`.
- Version in the path, `/api/v1`. Health endpoints sit outside it, unversioned.

## Dependency injection: `Depends` everywhere it can reach

Every object a handler uses arrives through FastAPI's dependency injection. Nothing reaches into
`app.state`, constructs its own collaborators, or imports a module-level instance.

`controller/dependencies.py` is the composition root, with one provider per object and an
`Annotated` alias for each:

```
resources(request)  ->  settings          SettingsDep
                    ->  database          DatabaseDep   ->  unit_of_work (yield)  UnitOfWorkDep
                    ->  payment_gateway   PaymentGatewayDep
                    ->  token_verifier    TokenVerifierDep  ->  authenticated (Security)
clock()                                   ClockDep

invoice_service(uow: UnitOfWorkDep, gateway: PaymentGatewayDep, clock: ClockDep)  InvoiceServiceDep
```

- **Process-wide resources** (the engine, the httpx clients, the signing-key cache, the settings)
  are created by the lifespan in `main.py` and stored as one typed `Resources` model on
  `app.state`. `resources()` is the only function that reads `app.state`; every other provider
  depends on it, or on another provider.
- **Request-scoped objects are built per request**: the unit of work (a `yield` dependency that
  rolls back on exit), the clients wrapping a pool, the services.
- **FastAPI caches a provider's result within one request.** Two dependents of `unit_of_work`
  share one session, so the service and anything else in the request see one transaction.
- **Services take their collaborators as constructor arguments** and know nothing about FastAPI.
  The provider is the only place that knows how to assemble one. That is what keeps a service
  unit-testable with plain autospec'd fakes.
- **Feature providers live beside the feature** (`controller/invoice/dependencies.py`: the
  service, the scope requirements). Shared ones live in `controller/dependencies.py`.
- **Aliases keep signatures short and uniform:**
  `async def ready(database: DatabaseDep) -> Health`.
- **Route-level `dependencies=[...]`** is for checks whose value the handler does not need
  (`CanWrite`, `require_json`). They run in order, before the handler's own parameters: the
  token first, then the content type, and only then the service, which opens a session.
- **Tests replace one object with `app.dependency_overrides[provider]`:**
  `app.dependency_overrides[clock] = FixedClock`, or a `token_verifier` whose key set comes from
  a MockTransport. So `create_app` takes `settings` and nothing else: each seam is a provider, not
  a parameter.

FastAPI cannot inject into middleware, exception handlers or the lifespan. Those are wired in
`main.py` with constructor arguments (`BodyLimitMiddleware(max_bytes=...)`). That is the only
place outside the providers that builds anything.

`require_json` goes on every endpoint with a body. Without it FastAPI accepts `text/plain`, tries
to validate the raw bytes, and answers with a confusing 400.

## Wire models

```python
class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, validate_by_name=True, validate_by_alias=True,
        serialize_by_alias=True, extra="ignore", frozen=True,
    )

class CreateInvoiceRequest(ApiModel):
    customer_id: UUID = Field(description="Customer the invoice is raised against")
    amount_cents: int = Field(gt=0, le=MAX_AMOUNT_CENTS, description="Amount in minor units (cents)")

    def to_command(self) -> CreateInvoice: ...
```

- **camelCase on the wire, snake_case in Python.** Validation errors report the alias.
- **`extra="ignore"`: unknown properties are accepted.** A client deployed ahead of this service
  must not get a 400. A test pins it.
- **`validate_by_name=True` is required** with an alias generator, or constructing the model in
  Python by field name fails at runtime.
- Required fields have no default, so absence is a named `Required` violation.
- Constraints in `Field(...)`, with descriptions and `examples` — they become the OpenAPI schema.
- Responses map from the domain with a `from_model` classmethod; never return a domain model or
  an entity from a handler.
- Page envelope: `PageResponse[T]` — `content`, `page`, `size`, `totalElements`, `totalPages`.

## OpenAPI is the contract

`/openapi.json` and `/docs` are on by default (`APP_DOCS_ENABLED=false` to remove them).

Every endpoint declares each error it can return with `problem_response(description)`, naming
the `details.reason` a client can branch on. Two corrections in `controller/openapi.py` make the generated
document tell the truth:

1. Extra responses declared with `model=` are documented under `application/json`; the problem
   schema is moved to `application/problem+json`.
2. FastAPI adds a 422 `HTTPValidationError` to every endpoint with parameters. This service never
   sends it — validation is a 400 problem — so the response and its schemas are removed.

Also set:

- `generate_unique_id_function=lambda route: route.name` — operationIds `create_invoice`, not
  `create_invoice_api_v1_invoices_post`. Generated clients name methods after them.
- One relative server, `/`, so the exported file is identical on every machine.

## The contract is generated, not written

`tests/unit/controller/test_openapi_contract.py` writes `contracts/api.yaml` from `app.openapi()`
(no Docker needed), and asserts: every `/api` operation declares a 400, every `{id}` operation a
404, every 4xx/5xx is documented as problem+json only, and `HTTPValidationError` is gone. CI runs
`git diff --exit-code contracts/` after the tests, so a contract change nobody committed fails the
build. The `frontend-developer` skill generates its types from that file.
