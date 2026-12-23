import re
from datetime import UTC
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)
from pydantic_core import PydanticCustomError

from abi_batch_document_processor.domain import (
    MAX_AMOUNT_MINOR_UNITS,
    MAX_CLAIMANT_NAME_LENGTH,
    MAX_CLAIMS_PER_BATCH,
    MAX_DOCUMENT_LENGTH,
    MAX_IDENTIFIER_LENGTH,
    ClaimInput,
    ClaimType,
    Currency,
    ProviderCode,
    normalize_identifier,
    normalize_provider_code,
)
from abi_batch_document_processor.services.models.ingestion import BatchInput

_UTC_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6}0*)?(?:Z|\+00:00)"
)
_INVALID_DOCUMENT_CHARACTERS = re.compile(r"[\x00\ud800-\udfff]")


def _normalize_provider(value: object) -> object:
    return normalize_provider_code(value) if isinstance(value, str) else value


def _normalize_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    try:
        return normalize_identifier(value)
    except ValueError as exc:
        raise PydanticCustomError("invalid_characters", str(exc)) from exc


def _require_utc_timestamp(value: object) -> str:
    if not isinstance(value, str) or not _UTC_DATETIME.fullmatch(value):
        raise PydanticCustomError(
            "invalid_utc_datetime",
            "Use a UTC timestamp with seconds, microsecond precision or less, "
            "and a Z or +00:00 suffix.",
        )
    return value


def _validate_document(value: str) -> str:
    if not value.strip():
        raise PydanticCustomError("blank_string", "Enter nonblank document text.")
    if _INVALID_DOCUMENT_CHARACTERS.search(value):
        raise PydanticCustomError(
            "invalid_characters",
            "Remove NUL characters and use valid Unicode.",
        )
    return value


NormalizedProvider = Annotated[ProviderCode, BeforeValidator(_normalize_provider)]
NormalizedIdentifier = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=MAX_IDENTIFIER_LENGTH),
    BeforeValidator(_normalize_text),
]
UTCDateTime = Annotated[
    AwareDatetime,
    BeforeValidator(_require_utc_timestamp),
    Field(
        description="UTC timestamp with seconds, microsecond precision or less, "
        "and a Z or +00:00 suffix."
    ),
]


class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    provider_code: NormalizedProvider
    external_claim_id: NormalizedIdentifier
    policy_number: NormalizedIdentifier
    claimant_name: Annotated[
        str,
        StringConstraints(
            strict=True, min_length=1, max_length=MAX_CLAIMANT_NAME_LENGTH
        ),
        BeforeValidator(_normalize_text),
    ]
    claim_type: ClaimType
    claimed_amount_minor_units: Annotated[
        int, Field(strict=True, ge=1, le=MAX_AMOUNT_MINOR_UNITS)
    ]
    currency: Currency
    received_at: UTCDateTime
    document_text: Annotated[
        str,
        StringConstraints(strict=True, min_length=1, max_length=MAX_DOCUMENT_LENGTH),
        AfterValidator(_validate_document),
    ]

    def to_input(self) -> ClaimInput:
        return ClaimInput(
            provider_code=self.provider_code,
            external_claim_id=self.external_claim_id,
            policy_number=self.policy_number,
            claimant_name=self.claimant_name,
            claim_type=self.claim_type,
            claimed_amount_minor_units=self.claimed_amount_minor_units,
            currency=self.currency,
            received_at=self.received_at.astimezone(UTC),
            document_text=self.document_text,
        )


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    claims: Annotated[
        list[ClaimRequest],
        Field(strict=True, min_length=1, max_length=MAX_CLAIMS_PER_BATCH),
    ]

    def to_input(self) -> BatchInput:
        return BatchInput(claims=tuple(claim.to_input() for claim in self.claims))


class BatchReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    batch_id: UUID
    claim_count: Annotated[int, Field(ge=1, le=MAX_CLAIMS_PER_BATCH)]
    submitted_at: AwareDatetime
    replayed: bool
