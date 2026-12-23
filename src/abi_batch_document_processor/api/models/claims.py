from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from abi_batch_document_processor.api.models.ingestion import (
    NormalizedIdentifier,
    NormalizedProvider,
    UTCDateTime,
)
from abi_batch_document_processor.domain import (
    ClaimStatus,
    ClaimType,
    Currency,
    ProviderCode,
)
from abi_batch_document_processor.services.models.search import (
    DEFAULT_PAGE_SIZE,
    MAX_CURSOR_LENGTH,
    MAX_PAGE_SIZE,
    ClaimSearch,
)


class ClaimSearchQuery(BaseModel):
    batch_id: UUID | None = None
    provider_code: NormalizedProvider | None = None
    external_claim_id: NormalizedIdentifier | None = None
    policy_number: NormalizedIdentifier | None = None
    submitted_from: Annotated[
        UTCDateTime | None, Field(description="Inclusive UTC submission start.")
    ] = None
    submitted_to: Annotated[
        UTCDateTime | None, Field(description="Exclusive UTC submission end.")
    ] = None
    cursor: Annotated[
        str | None,
        Field(max_length=MAX_CURSOR_LENGTH, description="Opaque page cursor."),
    ] = None
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE

    def to_search(self) -> ClaimSearch:
        return ClaimSearch(
            batch_id=self.batch_id,
            provider_code=self.provider_code,
            external_claim_id=self.external_claim_id,
            policy_number=self.policy_number,
            submitted_from=self.submitted_from,
            submitted_to=self.submitted_to,
            limit=self.limit,
        )


class ClaimSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    batch_id: UUID
    submitted_at: AwareDatetime
    created_at: AwareDatetime
    provider_code: ProviderCode
    external_claim_id: str
    policy_number: str
    claimant_name: str
    claim_type: ClaimType
    claimed_amount_minor_units: int
    currency: Currency
    received_at: AwareDatetime
    status: ClaimStatus


class ClaimPageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: tuple[ClaimSummaryResponse, ...]
    next_cursor: str | None
    has_more: bool


class ClaimDocumentResponse(BaseModel):
    claim_id: UUID
    document_text: str
