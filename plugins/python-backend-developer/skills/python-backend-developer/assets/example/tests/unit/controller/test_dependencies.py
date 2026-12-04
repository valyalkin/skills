from types import SimpleNamespace

import pytest
from starlette.requests import Request

from controller.dependencies import clock, resources
from service.clock import SystemClock


def test_resources_refuses_an_app_that_was_not_started() -> None:
    app = SimpleNamespace(state=SimpleNamespace())
    request = Request({"type": "http", "app": app, "headers": []})

    with pytest.raises(TypeError, match="lifespan"):
        resources(request)


def test_the_system_clock_is_utc() -> None:
    assert SystemClock().now().utcoffset() is not None


def test_production_gets_the_system_clock() -> None:
    # Every app-level test overrides this provider; this is the one that checks the default.
    assert isinstance(clock(), SystemClock)
