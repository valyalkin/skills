"""The outbound HTTP dependency, and the reason WireMock is in the test suite."""

from http import HTTPStatus
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from config.payment_gateway import PaymentGatewaySettings
from error.exceptions import Details, SystemException


class ChargeRequest(BaseModel):
    """The gateway's wire shapes live beside the client: they are its contract, not ours."""

    model_config = ConfigDict(
        alias_generator=to_camel, validate_by_name=True, serialize_by_alias=True, frozen=True
    )

    invoice_id: UUID
    amount_cents: int


class ChargeResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, validate_by_name=True, validate_by_alias=True, frozen=True
    )

    charge_id: str


def create_http_client(settings: PaymentGatewaySettings) -> httpx.AsyncClient:
    """One pooled client per process, with every timeout stated rather than inherited."""
    return httpx.AsyncClient(
        base_url=str(settings.base_url),
        timeout=httpx.Timeout(
            connect=settings.connect_timeout,
            read=settings.read_timeout,
            write=settings.read_timeout,
            pool=settings.connect_timeout,
        ),
    )


class PaymentGatewayClient:
    """Every failure mode of the upstream becomes a `SystemException` (503).

    A dependency being down, slow, or answering nonsense is this service's problem to report, not
    something the caller can fix by changing their request.
    """

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def charge(self, invoice_id: UUID, amount_cents: int) -> str:
        body = ChargeRequest(invoice_id=invoice_id, amount_cents=amount_cents)
        # Logged, never returned: a 5xx does not describe this service's internals.
        context: Details = {"invoiceId": invoice_id, "amountCents": amount_cents}
        try:
            response = await self._http.post(
                "/charges",
                content=body.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            return ChargeResponse.model_validate_json(response.content).charge_id
        except httpx.HTTPStatusError as exc:
            raise SystemException(
                f"Payment gateway answered {exc.response.status_code} for invoice {invoice_id}",
                {**context, "upstreamStatus": exc.response.status_code},
                HTTPStatus.SERVICE_UNAVAILABLE,
            ) from exc
        except httpx.HTTPError as exc:
            raise SystemException(
                f"Payment gateway call failed for invoice {invoice_id}",
                context,
                HTTPStatus.SERVICE_UNAVAILABLE,
            ) from exc
        except ValidationError as exc:
            raise SystemException(
                f"Payment gateway returned an unreadable charge for invoice {invoice_id}",
                context,
                HTTPStatus.SERVICE_UNAVAILABLE,
            ) from exc
