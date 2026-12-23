from collections import Counter
from datetime import datetime, timedelta

from abi_batch_document_processor.services.exceptions import BatchValidationError, Issue
from abi_batch_document_processor.services.models.ingestion import BatchInput

# Allow for small clock differences between claim providers and the API.
_FUTURE_TOLERANCE = timedelta(minutes=5)


def validate_batch(batch: BatchInput, *, now: datetime) -> None:
    """Collect business validation issues in input order."""
    key_counts = Counter(claim.key for claim in batch.claims)
    latest_receipt = now + _FUTURE_TOLERANCE
    issues: list[Issue] = []
    for index, claim in enumerate(batch.claims):
        if key_counts[claim.key] > 1:
            issues.append(
                Issue(
                    code="DUPLICATE_CLAIM_IN_BATCH",
                    message="Use each provider and external ID pair once per batch.",
                    claim_index=index,
                    field="external_claim_id",
                )
            )
        if claim.received_at > latest_receipt:
            issues.append(
                Issue(
                    code="RECEIVED_AT_IN_FUTURE",
                    message="Use a receipt time at most five minutes ahead of now.",
                    claim_index=index,
                    field="received_at",
                )
            )
    if issues:
        raise BatchValidationError(issues)
