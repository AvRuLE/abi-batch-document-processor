from fastapi import Request
from starlette._utils import get_route_path
from starlette.types import Scope

from abi_batch_document_processor.data.postgres import Postgres

BATCHES_PATH = "/api/v1/batches"
CLAIMS_PATH = "/api/v1/claims"


def get_postgres(request: Request) -> Postgres:
    postgres: Postgres = request.app.state.postgres
    return postgres


def is_batch_submission(scope: Scope) -> bool:
    return (
        scope["type"] == "http"
        and scope["method"] == "POST"
        and get_route_path(scope).rstrip("/") == BATCHES_PATH
    )


def is_business_request(scope: Scope) -> bool:
    if scope["type"] != "http":
        return False
    path = get_route_path(scope)
    return any(
        path == base or path.startswith(base + "/")
        for base in (BATCHES_PATH, CLAIMS_PATH)
    )
