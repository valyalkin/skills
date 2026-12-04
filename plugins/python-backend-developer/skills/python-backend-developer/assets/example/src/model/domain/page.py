"""A page of domain objects, as the repository returns it."""

from pydantic import BaseModel, ConfigDict, NonNegativeInt, PositiveInt


class PageRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: NonNegativeInt
    size: PositiveInt

    @property
    def offset(self) -> int:
        return self.page * self.size


class Page[T](BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[T]
    request: PageRequest
    total: NonNegativeInt

    @property
    def total_pages(self) -> int:
        return -(-self.total // self.request.size)
