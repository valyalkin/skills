# Errors

One rule: **every** error response is RFC 9457 `application/problem+json`, carries a stable `type`
URN and a `traceId`, and names what was wrong. Working code: `../assets/example/src/main/kotlin/com/example/invoices/error/`.

## The exception tree

```kotlin
open class BusinessException(          // 400, the caller can fix it
    val status: HttpStatus,
    override val message: String,
    val details: Map<String, Any> = emptyMap(),
    cause: Throwable? = null,
) : RuntimeException(message, cause) {
    init { require(status.is4xxClientError) { "..." } }
}

class NotFoundException(message, details)             : BusinessException  // 404
class DuplicateException(message, details)            : BusinessException  // 409
class UnprocessableEntityException(message, details)  : BusinessException  // 422
class SystemException(message, details, status)       : RuntimeException   // init: require is5xx
```

**A message and an optional map. That is the whole signature.** The status is a property of the
subclass, so a throw site cannot produce a mismatch — and no subclass needs a guard of its own.
Only the base class takes a status, and it checks that status is a 4xx.

```kotlin
throw NotFoundException(
    "Invoice $id was not found",
    mapOf("resource" to "invoice", "invoiceId" to id),
)
```

→ `detail: "Invoice 42 was not found"`, `details: {"resource":"invoice","invoiceId":"42"}`,
`type: urn:problem:invoices:not-found`, `title: "Not Found"`, status 404.

`title` defaults to the status reason phrase, which is what RFC 9457 wants: `title` describes the
problem *type*, `detail` the specific occurrence.

### `type` is a category, and `details` carries the specifics

Since an exception has no code of its own, `ProblemCodes.forStatus` derives the `type` from the
status — `not-found`, `conflict`, `unprocessable-entity`. That is a real trade-off against a
per-rule URN, and it has one consequence worth designing around: **two different 404s are
indistinguishable by `type`**. Anything a client must switch on goes in the map, by convention
under `reason`:

```kotlin
throw UnprocessableEntityException(
    "Invoice $id is already paid and cannot be cancelled",
    mapOf("reason" to "already-paid", "invoiceId" to id, "status" to entity.status),
)
```

Do that whenever more than one rule can answer with the same status; otherwise a client is left
pattern-matching on English. Framework failures that share a status but deserve separating — a
validation failure against an unparseable body, both 400 — pass their code explicitly from
`ProblemCodes`.

### What may go in the map

Neither rule is compiler-enforced, and both matter:

- **Scalars only** — strings, numbers, booleans, enums, UUIDs, instants, or lists of those. Never
  an entity, a DTO, or anything holding a lazy association: the map is serialised on the error
  path, so a JPA proxy in it means a second failure at the worst possible moment.
- **Nothing secret, and nothing the caller did not already send.** Assume the response is logged by
  something the caller does not control. This is the same reasoning that keeps `rejectedValue` out
  of `errors`.

### 5xx is the exception

`SystemException`'s message *and* map are logged, never returned — the response carries the fixed
safe detail and no `details` object at all. A 4xx describes the caller's own request back to them;
a 5xx describes this service's internals. An integration test asserts `$.details` does not exist on
a 503.

**Only `service/` throws these.** Controllers never catch. Repositories know nothing about HTTP.

## The handler

`@RestControllerAdvice`, and every method returns a plain `ProblemDetail`:

```kotlin
@ExceptionHandler(NotFoundException::class)
fun handleNotFound(exception: NotFoundException, request: HttpServletRequest): ProblemDetail =
    clientError(exception, request)
```

Spring applies the `ProblemDetail`'s own `status` to the response, so no `ResponseEntity` is
needed here — an error never justifies one. There is one handler per custom
type (`NotFoundException`, `DuplicateException`, `UnprocessableEntityException`,
`BusinessException`, `SystemException`); Spring picks the most specific, and the `BusinessException`
handler automatically covers any subclass added later.

Logging: 4xx at WARN with no stack trace, 5xx at ERROR with the cause, both quoting the traceId
the client received.

**Do not extend `ResponseEntityExceptionHandler`.** Its handlers return `ResponseEntity<Object>`
and reintroduce the type the project has banned, and its default bodies do not carry `traceId` or
`errors`. Map the framework's exceptions explicitly instead — the full list is below.

## Framework exceptions that must be mapped

Each of these otherwise answers in Spring's own shape, which is *not* this service's contract:

| Exception | Status | Must report |
| --- | --- | --- |
| `MethodArgumentNotValidException` | 400 | Every field error, with pointer + constraint name |
| `HandlerMethodValidationException` | 400 | The offending parameter |
| `ConstraintViolationException` | 400 | The property path |
| `HttpMessageNotReadableException` | 400 | Missing/unknown/wrong-typed field by name — never the parser's message |
| `MethodArgumentTypeMismatchException` | 400 | Parameter name + expected type |
| `MissingServletRequestParameterException` | 400 | Parameter name |
| `MissingRequestHeaderException` | 400 | Header name |
| `NoResourceFoundException` | 404 | Method + path |
| `HttpRequestMethodNotSupportedException` | 405 | What is supported |
| `HttpMediaTypeNotSupportedException` | 415 | What to send instead |
| `HttpMediaTypeNotAcceptableException` | 406 | — |
| `MaxUploadSizeExceededException` | 413 | — |
| `DataIntegrityViolationException` | 409 | Nothing: the message contains the constraint name and values, so it is logged only |
| `OptimisticLockingFailureException` | 409 | Re-read and retry |
| `AccessDeniedException` | 401/403 | 401 if anonymous, 403 if authenticated |
| `Exception` | 500 | Nothing but the traceId |

Protocol-level codes live in `error/ProblemCodes.kt`, shared because the handler, the error
controller and the security entry points must all name the same conditions.

## Naming the field: the part that gets skipped

`ViolationExtractor` turns each framework failure into `FieldViolation(pointer, field, code, message)`:

- **pointer** is an RFC 6901 JSON Pointer (`#/lines/2/quantity`), built from `FieldError.field`,
  `ConstraintViolation.propertyPath`, or Jackson's `path`. A dotted name alone is ambiguous for
  array elements; the pointer is not.
- **code** is stable and machine-readable — the constraint annotation name (`NotBlank`, `Positive`),
  or `Required`, `TypeMismatch`, `Unknown`. Clients branch on it. **message** is for people and may
  be reworded.
- **no `rejectedValue`.** Request bodies carry personal data and problem responses get logged
  downstream. The *expected type* goes in the message instead.

Specific cases, all asserted in `GlobalExceptionHandlerIT`:

| Request | Answer |
| --- | --- |
| `{"amountCents":-1}` | `pointer: #/amountCents, code: Positive` |
| `{}` (required field absent) | `code: Required`, named — not "malformed JSON" |
| `{"amountCents":"abc"}` | `code: TypeMismatch, message: must be a valid Long`; `abc` never echoed |
| `{"discountPct":10}` (unknown) | `code: Unknown`, named |
| `{not json` | 400 `malformed-request`, parser message withheld |
| `/invoices/not-a-uuid` | `field: id, code: TypeMismatch` |

**Unknown properties are accepted, not rejected.** Jackson 3 ignores them by default and
`JacksonConfig` keeps it that way: a request carrying a field this version does not know is a
client that was deployed first, not a bad request. Rejecting it means the two services can only be
released in one order. The cost is that a misspelled *optional* field is silently dropped, which is
the client's contract tests' job to catch, not a 400 from here.

`ViolationExtractor` still knows how to name an unknown property, so a service that genuinely owns
both ends can switch `FAIL_ON_UNKNOWN_PROPERTIES` on and get a field-level error for free. An
integration test pins the tolerant behaviour so the choice is explicit rather than inherited.

## Nothing escapes: the two paths the advice cannot see

An `@ExceptionHandler` only sees failures raised inside the `DispatcherServlet`.

1. **Security.** A missing or invalid token is rejected in the filter chain. Both the resource
   server's entry point *and* `exceptionHandling`'s must be wired — see `auth.md`.
2. **Container error dispatch.** A failure in a servlet filter, or a response the container
   produces itself, goes to `/error`, where Boot's `BasicErrorController` would answer in a
   different JSON shape. Declaring an `ErrorController` bean replaces it:

```kotlin
@RestController
class ProblemErrorController(...) : ErrorController {
    @RequestMapping("\${server.error.path:\${error.path:/error}}")
    fun handleError(request: HttpServletRequest): ProblemDetail { ... }
}
```

It reports **the status the container chose** and only decides which `type` describes it. Two
details that bite:

- Match on the numeric status code, not on an `HttpStatus` constant. Several codes have more than
  one constant — 413 is both `PAYLOAD_TOO_LARGE` and, since RFC 9110, `CONTENT_TOO_LARGE` — and
  `HttpStatus.resolve` does not promise which it returns. An identity comparison against the wrong
  alias silently falls through and rewrites the status.
- Set `server.error.whitelabel.enabled: false`, so a gap is a visible failure rather than an HTML page.

## Keeping the guarantee

`GlobalExceptionHandlerIT` drives one real request per error shape — 404 (resource and path), 409,
422, bean validation, missing field, wrong type, malformed JSON, bad path variable, missing param,
missing header, 405, 415, 500, 503 — and asserts for each: the status, the
`type`, a non-`unknown` `traceId`, the `X-Request-Id` header, `application/problem+json`, the exact
pointers and codes, and the **absence** of parser text, SQL, class names and rejected values.
`GlobalExceptionHandlerTest` covers the handlers that are awkward to provoke over HTTP (optimistic
lock, oversized upload, 406).

Without that pair, "every error is a ProblemDetail" is an intention. With it, it is a property of
the build.
