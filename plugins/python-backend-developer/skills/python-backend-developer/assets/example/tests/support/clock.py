from datetime import UTC, datetime

NOW = datetime(2026, 10, 23, 9, 15, tzinfo=UTC)


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now
