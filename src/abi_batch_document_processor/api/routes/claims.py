from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from abi_batch_document_processor.api.dependencies import CLAIMS_PATH, get_postgres
from abi_batch_document_processor.api.models.claims import (
    ClaimDocumentResponse,
    ClaimPageResponse,
    ClaimSearchQuery,
)
from abi_batch_document_processor.api.models.errors import ErrorIssue, error_responses
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.services.claims import (
    SearchValidationError,
    get_document,
    search_claims,
)

router = APIRouter(prefix=CLAIMS_PATH, tags=["claims"])


@router.get(
    "",
    summary="Search claim metadata",
    responses=error_responses(
        {
            422: "A search parameter failed validation.",
            500: "An unexpected error occurred.",
            503: "The database is temporarily unavailable or busy.",
        }
    ),
)
async def list_claims(
    query: Annotated[ClaimSearchQuery, Query()],
    postgres: Annotated[Postgres, Depends(get_postgres)],
) -> ClaimPageResponse:
    try:
        page = await search_claims(postgres, query.to_search(), query.cursor)
    except SearchValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "VALIDATION_ERROR",
                "message": "Correct the highlighted issues and try again.",
                "errors": [ErrorIssue.model_validate(exc.issue).model_dump()],
            },
        ) from None
    return ClaimPageResponse.model_validate(page)


@router.get(
    "/{claim_id}/document",
    summary="Retrieve a claim document",
    responses=error_responses(
        {
            404: "The claim was not found.",
            422: "The claim ID failed validation.",
            500: "An unexpected error occurred.",
            503: "The database is temporarily unavailable or busy.",
        }
    ),
)
async def read_document(
    claim_id: UUID,
    postgres: Annotated[Postgres, Depends(get_postgres)],
) -> ClaimDocumentResponse:
    document_text = await get_document(postgres, claim_id)
    if document_text is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "CLAIM_NOT_FOUND",
                "message": "The requested claim was not found.",
                "errors": [],
            },
        )
    return ClaimDocumentResponse(claim_id=claim_id, document_text=document_text)
