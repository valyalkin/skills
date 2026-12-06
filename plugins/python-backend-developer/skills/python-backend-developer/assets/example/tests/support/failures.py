"""Endpoints that fail on purpose, for the error-contract tests.

Mounted only on test apps. They provoke the failures that are awkward to reach through the real
endpoints: a bare bug (500), a deep validation error, a stale write.
"""

from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from error.exceptions import BusinessException, SystemException
from model.api.base import ApiModel
from repository.database.errors import DuplicateRecordError, StaleRecordError

router = APIRouter(prefix="/test/failures")


class Line(ApiModel):
    quantity: int = Field(gt=0)
    sku: str = Field(min_length=1)


class Order(ApiModel):
    lines: list[Line]


class Echo(BaseModel):
    ok: bool


@router.get("/bug")
async def bug() -> Echo:
    msg = "SELECT * FROM secrets WHERE password = 'hunter2'"
    raise RuntimeError(msg)


@router.get("/business")
async def business() -> Echo:
    raise BusinessException("You asked for something impossible", {"reason": "impossible"})


@router.get("/system")
async def system() -> Echo:
    raise SystemException("disk full on /var/lib/secret", {"volume": "/var/lib/secret"})


@router.get("/stale")
async def stale() -> Echo:
    raise StaleRecordError


@router.get("/duplicate")
async def duplicate() -> Echo:
    raise DuplicateRecordError("ux_secret_constraint")


@router.get("/http/{status}")
async def http(status: int) -> Echo:
    raise HTTPException(status, detail="framework text that must not reach the client")


@router.get("/stream")
async def stream() -> StreamingResponse:
    async def body() -> AsyncIterator[bytes]:
        yield b"partial"
        msg = "failed mid-stream"
        raise RuntimeError(msg)

    return StreamingResponse(body(), status_code=HTTPStatus.OK)


@router.get("/params")
async def params(
    limit: Annotated[int, Query()],
    x_tenant: Annotated[str, Header()],
) -> Echo:
    return Echo(ok=limit > 0 and bool(x_tenant))


@router.post("/orders")
async def orders(order: Order) -> Echo:
    return Echo(ok=bool(order.lines))
