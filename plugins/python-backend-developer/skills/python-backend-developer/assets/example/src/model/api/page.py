"""The service's own page envelope: the same five fields as the Kotlin service."""

from collections.abc import Callable
from typing import Self

from model.api.base import ApiModel
from model.domain.page import Page


class PageResponse[T](ApiModel):
    content: list[T]
    page: int
    size: int
    total_elements: int
    total_pages: int

    @classmethod
    def from_page[S](cls, page: Page[S], convert: Callable[[S], T]) -> Self:
        return cls(
            content=[convert(item) for item in page.items],
            page=page.request.page,
            size=page.request.size,
            total_elements=page.total,
            total_pages=page.total_pages,
        )
