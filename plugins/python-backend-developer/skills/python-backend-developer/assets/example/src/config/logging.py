"""Logging setup: one line per event, every line carrying the request id."""

import logging
import sys

from config.app import LogLevel
from error.request_id import current_request_id

FORMAT = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"


class RequestIdFilter(logging.Filter):
    """Stamps the current request id onto every record, so a traceId finds its log lines."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id()
        return True


def configure_logging(level: LogLevel) -> None:
    """Replace the root handlers. Idempotent, so tests can build the app more than once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(FORMAT))
    handler.addFilter(RequestIdFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # uvicorn's access log duplicates what the request id middleware already makes traceable.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
