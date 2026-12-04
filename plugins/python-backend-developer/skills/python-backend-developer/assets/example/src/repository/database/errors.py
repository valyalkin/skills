"""Persistence failures, in this package's own words, so no caller has to import SQLAlchemy."""


class DuplicateRecordError(Exception):
    """A write broke a unique constraint. The service decides whether that is a 409."""

    def __init__(self, constraint: str | None) -> None:
        super().__init__(f"unique constraint violated: {constraint or 'unknown'}")
        self.constraint = constraint


class StaleRecordError(Exception):
    """The row changed since it was read. Rendered as 409 concurrent-modification."""
