"""The RFC 9457 problem document: the one shape every error response takes."""

from datetime import datetime

from pydantic import Field

from error.exceptions import DetailValue
from model.api.base import ApiModel


class FieldViolation(ApiModel):
    """One entry of `errors`: which field, which rule, in words a person can read.

    There is deliberately **no rejected value**. Request bodies carry personal data and problem
    responses get logged downstream.
    """

    pointer: str = Field(
        description="RFC 6901 JSON Pointer to the field", examples=["#/amountCents"]
    )
    field: str = Field(
        description="The field's name as the caller sent it", examples=["amountCents"]
    )
    code: str = Field(
        description="Stable, machine-readable rule name: Required, TypeMismatch, Unknown, or the "
        "constraint that failed (GreaterThan, LessThanEqual, StringTooShort, ...)",
        examples=["GreaterThan"],
    )
    message: str = Field(description="For people; may be reworded", examples=["must be > 0"])


class ProblemDetail(ApiModel):
    """application/problem+json, as RFC 9457 defines it plus three extension members."""

    type: str = Field(
        default="about:blank",
        description="Always about:blank: branch on status, errors[].code and details.reason",
    )
    title: str = Field(examples=["Not Found"])
    status: int = Field(examples=[404])
    detail: str = Field(examples=["Invoice 6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e was not found"])
    instance: str = Field(examples=["/api/v1/invoices/6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e"])
    timestamp: datetime
    trace_id: str = Field(
        description="Quote this when reporting a problem", examples=["4be0baf6ee174255"]
    )
    errors: list[FieldViolation] | None = Field(
        default=None, description="Present on validation failures: one entry per offending field"
    )
    details: dict[str, DetailValue] | None = Field(
        default=None,
        description="Present on 4xx raised by a business rule: what a client can branch on, "
        "conventionally including a `reason`",
    )
