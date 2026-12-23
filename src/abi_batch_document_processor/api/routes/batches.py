from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response

from abi_batch_document_processor.api.dependencies import BATCHES_PATH, get_postgres
from abi_batch_document_processor.api.models.errors import error_responses
from abi_batch_document_processor.api.models.ingestion import (
    BatchReceiptResponse,
    BatchRequest,
)
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.services.ingestion import ingest_batch

router = APIRouter(prefix=BATCHES_PATH, tags=["batches"])


@router.post(
    "",
    status_code=201,
    summary="Submit an atomic claim batch",
    response_description="The batch was committed.",
    responses={
        200: {
            "model": BatchReceiptResponse,
            "description": "An equivalent batch was already committed with this key.",
        },
        **error_responses(
            {
                400: "The body is malformed JSON.",
                409: "Claims already exist or this key belongs to a different batch.",
                413: "The request body exceeds 10 MiB.",
                415: "The request must use application/json.",
                422: "The batch or idempotency key failed validation.",
                500: "An unexpected error occurred.",
                503: "The database is temporarily unavailable or busy. "
                "Retry with the same idempotency key.",
            }
        ),
    },
)
async def submit_batch(
    body: BatchRequest,
    idempotency_key: Annotated[
        UUID,
        Header(
            alias="Idempotency-Key",
            description="A client-generated UUID. Reuse it for retries of this batch.",
        ),
    ],
    request: Request,
    response: Response,
    postgres: Annotated[Postgres, Depends(get_postgres)],
) -> BatchReceiptResponse:
    request.state.batch_claim_count = len(body.claims)
    batch = body.to_input()
    receipt = await ingest_batch(postgres, batch, idempotency_key)
    # The service returns only after its transaction has completed.
    request.state.batch_outcome = "replayed" if receipt.replayed else "created"
    if receipt.replayed:
        response.status_code = 200
    return BatchReceiptResponse.model_validate(receipt)
