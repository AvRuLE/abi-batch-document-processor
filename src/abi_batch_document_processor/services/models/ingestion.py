from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from abi_batch_document_processor.domain import ClaimInput


@dataclass(frozen=True)
class BatchInput:
    claims: tuple[ClaimInput, ...]


@dataclass(frozen=True)
class BatchReceipt:
    batch_id: UUID
    claim_count: int
    submitted_at: datetime
    replayed: bool
