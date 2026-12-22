from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

from abi_batch_document_processor.data.postgres import Postgres

router = APIRouter(prefix="/api/v1/health", tags=["health"])


class HealthStatus(BaseModel):
    status: Literal["ok", "unready"]


def get_postgres(request: Request) -> Postgres:
    postgres: Postgres = request.app.state.postgres
    return postgres


@router.get(
    "/live",
    summary="Check API liveness",
    response_description="The API process is responding.",
)
async def live() -> HealthStatus:
    """Check that the API is responding independently of PostgreSQL."""
    return HealthStatus(status="ok")


@router.get(
    "/ready",
    summary="Check database readiness",
    response_description="PostgreSQL accepted a test query.",
    responses={
        503: {
            "model": HealthStatus,
            "description": "PostgreSQL is unavailable or the check timed out.",
        },
    },
)
async def ready(
    response: Response, postgres: Annotated[Postgres, Depends(get_postgres)]
) -> HealthStatus:
    if await postgres.is_ready():
        return HealthStatus(status="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthStatus(status="unready")
