package com.example.invoices.error

import org.springframework.http.HttpStatus

/**
 * The `type` URNs this service emits, and the mapping from a status to one.
 *
 * Since an exception carries no code of its own, the `type` of a thrown error is derived from its
 * status: it names the *category* of problem (`not-found`, `conflict`, `unprocessable-entity`) and
 * the exception's `details` map carries the specifics. Framework failures that share a status but
 * are worth distinguishing - a validation failure against an unparseable body, both 400 - pass
 * their code explicitly.
 *
 * Trade-off worth knowing: a client can no longer branch on a per-rule `type`. Two different 404s
 * look the same at that level, so anything a client needs to switch on belongs in `details` (a
 * `reason` or `resource` key), not in prose.
 */
object ProblemCodes {
    const val BAD_REQUEST = "bad-request"
    const val VALIDATION_FAILED = "validation-failed"
    const val MALFORMED_REQUEST = "malformed-request"
    const val UNAUTHENTICATED = "unauthenticated"
    const val ACCESS_DENIED = "access-denied"
    const val NOT_FOUND = "not-found"
    const val ENDPOINT_NOT_FOUND = "endpoint-not-found"
    const val METHOD_NOT_ALLOWED = "method-not-allowed"
    const val NOT_ACCEPTABLE = "not-acceptable"
    const val CONFLICT = "conflict"
    const val CONCURRENT_MODIFICATION = "concurrent-modification"
    const val UNPROCESSABLE_ENTITY = "unprocessable-entity"
    const val UNSUPPORTED_MEDIA_TYPE = "unsupported-media-type"
    const val PAYLOAD_TOO_LARGE = "payload-too-large"
    const val INTERNAL_ERROR = "internal-error"
    const val UPSTREAM_UNAVAILABLE = "upstream-unavailable"

    /**
     * Matched on the numeric code rather than on an HttpStatus constant: several codes have more
     * than one constant (413 is both PAYLOAD_TOO_LARGE and, since RFC 9110, CONTENT_TOO_LARGE) and
     * an identity comparison against the wrong alias silently falls through.
     */
    fun forStatus(status: HttpStatus): String =
        when (status.value()) {
            HttpStatus.BAD_REQUEST.value() -> BAD_REQUEST
            HttpStatus.UNAUTHORIZED.value() -> UNAUTHENTICATED
            HttpStatus.FORBIDDEN.value() -> ACCESS_DENIED
            HttpStatus.NOT_FOUND.value() -> NOT_FOUND
            HttpStatus.METHOD_NOT_ALLOWED.value() -> METHOD_NOT_ALLOWED
            HttpStatus.NOT_ACCEPTABLE.value() -> NOT_ACCEPTABLE
            HttpStatus.CONFLICT.value() -> CONFLICT
            HttpStatus.UNPROCESSABLE_ENTITY.value() -> UNPROCESSABLE_ENTITY
            HttpStatus.UNSUPPORTED_MEDIA_TYPE.value() -> UNSUPPORTED_MEDIA_TYPE
            HttpStatus.PAYLOAD_TOO_LARGE.value() -> PAYLOAD_TOO_LARGE
            HttpStatus.SERVICE_UNAVAILABLE.value() -> UPSTREAM_UNAVAILABLE
            else -> if (status.is4xxClientError) BAD_REQUEST else INTERNAL_ERROR
        }
}
