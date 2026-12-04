"""A typed client for WireMock's admin API: stubs and request journal, nothing more."""

from enum import StrEnum
from typing import Self

import httpx
from pydantic import BaseModel, ConfigDict, JsonValue
from pydantic.alias_generators import to_camel


class _Admin(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, validate_by_name=True, serialize_by_alias=True, frozen=True
    )


class Fault(StrEnum):
    CONNECTION_RESET_BY_PEER = "CONNECTION_RESET_BY_PEER"
    EMPTY_RESPONSE = "EMPTY_RESPONSE"
    MALFORMED_RESPONSE_CHUNK = "MALFORMED_RESPONSE_CHUNK"


class RequestPattern(_Admin):
    method: str
    url_path: str


class ResponseDefinition(_Admin):
    status: int = 200
    json_body: JsonValue | None = None
    body: str | None = None
    headers: dict[str, str] | None = None
    fixed_delay_milliseconds: int | None = None
    fault: Fault | None = None


class StubMapping(_Admin):
    request: RequestPattern
    response: ResponseDefinition


class LoggedRequest(_Admin):
    url: str
    method: str
    body: str
    headers: dict[str, JsonValue]


class _Journal(_Admin):
    requests: list[LoggedRequest]


class _Count(_Admin):
    count: int


class WireMock:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self._admin = httpx.AsyncClient(base_url=f"{base_url}/__admin", timeout=5.0)

    async def stub(self, request: RequestPattern, response: ResponseDefinition) -> Self:
        mapping = StubMapping(request=request, response=response)
        reply = await self._admin.post(
            "/mappings", content=mapping.model_dump_json(exclude_none=True)
        )
        reply.raise_for_status()
        return self

    async def count(self, request: RequestPattern) -> int:
        reply = await self._admin.post("/requests/count", content=request.model_dump_json())
        reply.raise_for_status()
        return _Count.model_validate_json(reply.content).count

    async def find(self, request: RequestPattern) -> list[LoggedRequest]:
        reply = await self._admin.post("/requests/find", content=request.model_dump_json())
        reply.raise_for_status()
        return _Journal.model_validate_json(reply.content).requests

    async def reset(self) -> None:
        (await self._admin.post("/reset")).raise_for_status()

    async def close(self) -> None:
        await self._admin.aclose()
