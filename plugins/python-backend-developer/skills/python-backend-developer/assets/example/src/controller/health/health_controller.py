"""Kubernetes probes. Unversioned and outside /api: they are for the platform, not for clients.

Public: no `Security` dependency, because a probe carries no token.
"""

from http import HTTPStatus

from fastapi import APIRouter

from controller.dependencies import DatabaseDep
from controller.openapi import problem_response
from error.exceptions import SystemException
from model.api.base import ApiModel

router = APIRouter(prefix="/health", tags=["Health"])


class Health(ApiModel):
    status: str


@router.get("/live", summary="Liveness: the process is serving requests")
async def live() -> Health:
    # Deliberately checks nothing else. A failing database must not get every pod restarted.
    return Health(status="UP")


@router.get(
    "/ready",
    summary="Readiness: the service can do useful work",
    responses={503: problem_response("The database is unreachable")},
)
async def ready(database: DatabaseDep) -> Health:
    # A pod whose database is unreachable leaves the load-balancer rotation instead of serving 500s.
    try:
        await database.ping()
    except Exception as exc:
        raise SystemException(
            "Readiness check failed: database unreachable", status=HTTPStatus.SERVICE_UNAVAILABLE
        ) from exc
    return Health(status="UP")
