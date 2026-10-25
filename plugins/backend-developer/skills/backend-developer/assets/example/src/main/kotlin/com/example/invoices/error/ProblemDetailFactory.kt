package com.example.invoices.error

import jakarta.servlet.http.HttpServletRequest
import org.springframework.http.HttpStatus
import org.springframework.http.HttpStatusCode
import org.springframework.http.ProblemDetail
import org.springframework.stereotype.Component
import java.net.URI
import java.time.Instant

/**
 * Builds the one response shape this service produces for errors: RFC 9457 problem+json.
 *
 * Fields are copied in explicitly. Nothing reflects over the exception, so a message, a SQL
 * fragment or a class name cannot reach the client by accident.
 */
@Component
class ProblemDetailFactory {
    fun create(
        status: HttpStatusCode,
        code: String,
        detail: String,
        request: HttpServletRequest,
        title: String = titleFor(status),
        violations: List<FieldViolation> = emptyList(),
        details: Map<String, Any> = emptyMap(),
    ): ProblemDetail =
        ProblemDetail.forStatusAndDetail(status, detail).apply {
            type = URI.create(TYPE_PREFIX + code)
            this.title = title
            instance = URI.create(request.requestURI)
            setProperty("timestamp", Instant.now())
            setProperty("traceId", RequestId.of(request))
            if (violations.isNotEmpty()) {
                setProperty("errors", violations)
            }
            if (details.isNotEmpty()) {
                setProperty("details", details)
            }
        }

    /**
     * A 4xx the service raised itself. Its `details` map is published, because a 4xx describes the
     * caller's own request back to them.
     */
    fun from(
        exception: BusinessException,
        request: HttpServletRequest,
    ): ProblemDetail =
        create(
            status = exception.status,
            code = ProblemCodes.forStatus(exception.status),
            detail = exception.message,
            request = request,
            details = exception.details,
        )

    /**
     * 5xx responses never describe what actually broke: no message, and no `details` map either.
     * The cause and the context are logged against the traceId instead, which is the only thing a
     * caller needs in order to report it.
     */
    fun serverError(
        status: HttpStatusCode,
        code: String,
        request: HttpServletRequest,
    ): ProblemDetail = create(status, code, SAFE_SERVER_DETAIL, request)

    companion object {
        /**
         * Every `type` this service emits starts here. It is API surface, so it is written out
         * once and never built from a value that could change between environments.
         */
        const val TYPE_PREFIX: String = "urn:problem:invoices:"

        const val SAFE_SERVER_DETAIL: String =
            "The request could not be completed. Quote the traceId when reporting this."

        private fun titleFor(status: HttpStatusCode): String =
            HttpStatus.resolve(status.value())?.reasonPhrase ?: "Error"
    }
}
