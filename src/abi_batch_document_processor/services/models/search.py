from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from abi_batch_document_processor.domain import (
    ClaimStatus,
    ClaimType,
    Currency,
    ProviderCode,
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
MAX_CURSOR_LENGTH = 1024


@dataclass(frozen=True)
class ClaimSearch:
    batch_id: UUID | None = None
    provider_code: ProviderCode | None = None
    external_claim_id: str | None = None
    policy_number: str | None = None
    submitted_from: datetime | None = None
    submitted_to: datetime | None = None
    limit: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True)
class ClaimCursor:
    submitted_at: datetime
    batch_id: UUID
    provider_code: ProviderCode
    external_claim_id: str


@dataclass(frozen=True)
class ClaimSummary:
    id: UUID
    batch_id: UUID
    submitted_at: datetime
    created_at: datetime
    provider_code: ProviderCode
    external_claim_id: str
    policy_number: str
    claimant_name: str
    claim_type: ClaimType
    claimed_amount_minor_units: int
    currency: Currency
    received_at: datetime
    status: ClaimStatus


@dataclass(frozen=True)
class ClaimPage:
    items: tuple[ClaimSummary, ...]
    next_cursor: str | None

    @property
    def has_more(self) -> bool:
        return self.next_cursor is not None
