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


@router.get("/live")
async def live() -> HealthStatus:
    return HealthStatus(status="ok")


@router.get("/ready", responses={503: {"model": HealthStatus}})
async def ready(
    response: Response, postgres: Annotated[Postgres, Depends(get_postgres)]
) -> HealthStatus:
    if await postgres.is_ready():
        return HealthStatus(status="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthStatus(status="unready")
