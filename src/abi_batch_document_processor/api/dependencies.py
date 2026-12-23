from fastapi import Request

from abi_batch_document_processor.data.postgres import Postgres

BATCHES_PATH = "/api/v1/batches"
CLAIMS_PATH = "/api/v1/claims"


def get_postgres(request: Request) -> Postgres:
    postgres: Postgres = request.app.state.postgres
    return postgres
