package com.example.invoices.error

import org.assertj.core.api.Assertions.assertThat
import org.assertj.core.api.Assertions.assertThatThrownBy
import org.junit.jupiter.api.Test
import org.springframework.http.HttpStatus
import java.util.UUID

/**
 * Each exception takes a message and an optional details map, and nothing else. The status is a
 * property of the type, so a throw site cannot produce a mismatch - which is why the subclasses
 * need no guards and only the base class checks anything.
 */
class ExceptionHierarchyTest {
    @Test
    fun `each subclass pins its own status`() {
        assertThat(NotFoundException("x").status).isEqualTo(HttpStatus.NOT_FOUND)
        assertThat(DuplicateException("x").status).isEqualTo(HttpStatus.CONFLICT)
        assertThat(UnprocessableEntityException("x").status).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY)
        assertThat(SystemException("x").status).isEqualTo(HttpStatus.INTERNAL_SERVER_ERROR)
    }

    @Test
    fun `details default to empty, so the simple case stays a one-liner`() {
        assertThat(NotFoundException("x").details).isEmpty()
        assertThat(SystemException("x").details).isEmpty()
    }

    @Test
    fun `details are carried through unchanged`() {
        val id = UUID.randomUUID()

        val exception =
            NotFoundException("Invoice $id was not found", mapOf("resource" to "invoice", "invoiceId" to id))

        assertThat(exception.details)
            .containsEntry("resource", "invoice")
            .containsEntry("invoiceId", id)
            .hasSize(2)
    }

    @Test
    fun `the message is the exception message, so a log line and a stack trace both read well`() {
        assertThat(NotFoundException("Invoice 42 was not found").message)
            .isEqualTo("Invoice 42 was not found")
    }

    @Test
    fun `the base class refuses a status that is not a client error`() {
        assertThatThrownBy { BusinessException(HttpStatus.INTERNAL_SERVER_ERROR, "x") }
            .isInstanceOf(IllegalArgumentException::class.java)
            .hasMessageContaining("client error")
    }

    @Test
    fun `a system exception refuses a status that is not a server failure`() {
        assertThatThrownBy { SystemException("x", status = HttpStatus.BAD_REQUEST) }
            .isInstanceOf(IllegalArgumentException::class.java)
            .hasMessageContaining("server failure")
    }

    @Test
    fun `a subclass is still a BusinessException, so one handler covers them all`() {
        assertThat(NotFoundException("x")).isInstanceOf(BusinessException::class.java)
        assertThat(DuplicateException("x")).isInstanceOf(BusinessException::class.java)
        assertThat(UnprocessableEntityException("x")).isInstanceOf(BusinessException::class.java)
    }

    @Test
    fun `the cause is preserved, so a lost race keeps its database exception`() {
        val cause = IllegalStateException("constraint violated")

        assertThat(DuplicateException("x", emptyMap(), cause).cause).isSameAs(cause)
    }

    @Test
    fun `the type of a thrown error is derived from its status`() {
        assertThat(ProblemCodes.forStatus(HttpStatus.NOT_FOUND)).isEqualTo("not-found")
        assertThat(ProblemCodes.forStatus(HttpStatus.CONFLICT)).isEqualTo("conflict")
        assertThat(ProblemCodes.forStatus(HttpStatus.UNPROCESSABLE_ENTITY)).isEqualTo("unprocessable-entity")
        assertThat(ProblemCodes.forStatus(HttpStatus.SERVICE_UNAVAILABLE)).isEqualTo("upstream-unavailable")
        // 413 has two constants; matching on the numeric code is what keeps this stable.
        assertThat(ProblemCodes.forStatus(HttpStatus.PAYLOAD_TOO_LARGE)).isEqualTo("payload-too-large")
        assertThat(ProblemCodes.forStatus(HttpStatus.CONTENT_TOO_LARGE)).isEqualTo("payload-too-large")
        // An unenumerated status still yields a sane category rather than nothing.
        assertThat(ProblemCodes.forStatus(HttpStatus.I_AM_A_TEAPOT)).isEqualTo("bad-request")
        assertThat(ProblemCodes.forStatus(HttpStatus.BAD_GATEWAY)).isEqualTo("internal-error")
    }
}
