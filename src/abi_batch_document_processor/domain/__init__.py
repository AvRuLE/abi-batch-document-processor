"""Shared claim data and value sets."""

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NamedTuple

MAX_IDENTIFIER_LENGTH = 128
MAX_CLAIMANT_NAME_LENGTH = 255
MAX_DOCUMENT_LENGTH = 50_000
MAX_CLAIMS_PER_BATCH = 100
MAX_AMOUNT_MINOR_UNITS = 9_007_199_254_740_991

# Keep identifiers free of control characters and encodable as UTF-8.
_INVALID_IDENTIFIER_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")


class ProviderCode(StrEnum):
    ALLIANZ = "ALLIANZ"
    AXA = "AXA"
    ZURICH = "ZURICH"
    AIG = "AIG"
    AVIVA = "AVIVA"
    GENERALI = "GENERALI"


class ClaimType(StrEnum):
    MOTOR = "MOTOR"
    HEALTH = "HEALTH"
    LIFE = "LIFE"
    PROPERTY = "PROPERTY"
    TRAVEL = "TRAVEL"
    LIABILITY = "LIABILITY"
    OTHER = "OTHER"


class Currency(StrEnum):
    EUR = "EUR"
    USD = "USD"
    GBP = "GBP"
    INR = "INR"
    JPY = "JPY"
    KWD = "KWD"


class ClaimStatus(StrEnum):
    IN_PROGRESS = "in_progress"


def normalize_provider_code(value: str) -> str:
    return value.strip().upper()


def normalize_identifier(value: str) -> str:
    if _INVALID_IDENTIFIER_CHARACTERS.search(value):
        raise ValueError("Remove control characters and use valid Unicode.")
    return value.strip()


class ClaimIdentity(NamedTuple):
    provider_code: str
    external_claim_id: str


@dataclass(frozen=True)
class ClaimInput:
    provider_code: ProviderCode
    external_claim_id: str
    policy_number: str
    claimant_name: str
    claim_type: ClaimType
    claimed_amount_minor_units: int
    currency: Currency
    received_at: datetime
    document_text: str

    @property
    def key(self) -> ClaimIdentity:
        return ClaimIdentity(
            provider_code=self.provider_code, external_claim_id=self.external_claim_id
        )
