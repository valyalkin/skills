package com.example.invoices.service

import com.example.invoices.error.DuplicateException
import com.example.invoices.error.NotFoundException
import com.example.invoices.error.UnprocessableEntityException
import com.example.invoices.model.Invoice
import com.example.invoices.model.InvoiceStatus
import com.example.invoices.repository.InvoiceRepository
import com.example.invoices.repository.toEntity
import com.example.invoices.repository.toModel
import org.springframework.dao.DataIntegrityViolationException
import org.springframework.data.domain.Page
import org.springframework.data.domain.Pageable
import org.springframework.data.repository.findByIdOrNull
import org.springframework.security.access.prepost.PreAuthorize
import org.springframework.stereotype.Service
import org.springframework.transaction.annotation.Transactional
import java.time.Clock
import java.util.UUID

/**
 * All the business logic, and the only layer that decides an outcome is a client error.
 *
 * It takes and returns `model` types, so nothing here depends on HTTP or on JPA. The repository is
 * an interface and the clock is injected, which is the whole reason the unit tests need no Spring
 * context and no database.
 */
@Service
@Transactional(readOnly = true)
class InvoiceService(
    private val invoices: InvoiceRepository,
    private val paymentGateway: PaymentGatewayClient,
    private val clock: Clock,
) {
    @PreAuthorize("hasAuthority('SCOPE_invoices:read')")
    fun get(id: UUID): Invoice =
        invoices.findByIdOrNull(id)?.toModel()
            ?: throw notFound(id)

    @PreAuthorize("hasAuthority('SCOPE_invoices:read')")
    fun list(
        status: InvoiceStatus?,
        pageable: Pageable,
    ): Page<Invoice> {
        val page =
            if (status == null) {
                invoices.findAll(pageable)
            } else {
                invoices.findAllByStatus(status, pageable)
            }
        return page.map { it.toModel() }
    }

    @PreAuthorize("hasAuthority('SCOPE_invoices:write')")
    @Transactional
    fun create(command: CreateInvoice): Invoice {
        if (invoices.existsByCustomerIdAndAmountCentsAndStatus(
                command.customerId,
                command.amountCents,
                InvoiceStatus.PENDING,
            )
        ) {
            throw DuplicateException(
                "Customer ${command.customerId} already has a pending invoice for ${command.amountCents}",
                mapOf(
                    "reason" to "pending-invoice-exists",
                    "customerId" to command.customerId,
                    "amountCents" to command.amountCents,
                ),
            )
        }

        val entity =
            Invoice(
                id = UUID.randomUUID(),
                customerId = command.customerId,
                amountCents = command.amountCents,
                status = InvoiceStatus.PENDING,
                createdAt = clock.instant(),
            ).toEntity()

        return try {
            invoices.save(entity).toModel()
        } catch (exception: DataIntegrityViolationException) {
            // The check above races: two concurrent requests both pass it and the partial unique
            // index decides. The loser gets the same 409 as if it had lost the check.
            throw DuplicateException(
                "Customer ${command.customerId} already has a pending invoice for ${command.amountCents}",
                mapOf(
                    "reason" to "pending-invoice-exists",
                    "customerId" to command.customerId,
                    "amountCents" to command.amountCents,
                ),
                exception,
            )
        }
    }

    @PreAuthorize("hasAuthority('SCOPE_invoices:write')")
    @Transactional
    fun cancel(id: UUID) {
        val entity =
            invoices.findByIdOrNull(id)
                ?: throw notFound(id)

        if (entity.status == InvoiceStatus.PAID) {
            throw UnprocessableEntityException(
                "Invoice $id is already paid and cannot be cancelled",
                // Two rules produce a 422 on this resource and the type says only
                // "unprocessable-entity", so the discriminator goes here.
                mapOf("reason" to "already-paid", "invoiceId" to id, "status" to entity.status),
            )
        }

        invoices.delete(entity)
    }

    @PreAuthorize("hasAuthority('SCOPE_invoices:write')")
    @Transactional
    fun pay(id: UUID): Invoice {
        val entity =
            invoices.findByIdOrNull(id)
                ?: throw notFound(id)

        if (!entity.toModel().payable) {
            // Understood, well formed, and refused: 422, not 400.
            throw UnprocessableEntityException(
                "Invoice $id is ${entity.status} and cannot be paid again",
                mapOf("reason" to "not-payable", "invoiceId" to id, "status" to entity.status),
            )
        }

        paymentGateway.charge(invoiceId = entity.id, amountCents = entity.amountCents)
        entity.status = InvoiceStatus.PAID
        return invoices.save(entity).toModel()
    }
}

/**
 * Raised from three places, so the message and the details stay in one.
 *
 * The keys are API surface in the same way a field name is: a client reads `details.resource` and
 * `details.invoiceId`, so renaming one breaks it.
 */
private fun notFound(id: UUID) =
    NotFoundException(
        "Invoice $id was not found",
        mapOf("resource" to "invoice", "invoiceId" to id),
    )

/** What the service needs in order to create an invoice - a model-level input, never a DTO. */
data class CreateInvoice(
    val customerId: UUID,
    val amountCents: Long,
)
