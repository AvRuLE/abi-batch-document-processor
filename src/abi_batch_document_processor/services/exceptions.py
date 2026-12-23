from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    claim_index: int | None = None
    field: str | None = None


class BatchError(Exception):
    code: str
    message: str

    def __init__(self, issues: Sequence[Issue] = ()) -> None:
        super().__init__(self.message)
        self.issues = tuple(issues)


class BatchValidationError(BatchError):
    code = "VALIDATION_ERROR"
    message = "Correct the highlighted issues and resubmit the batch."


class DuplicateClaimsError(BatchError):
    code = "DUPLICATE_CLAIMS"
    message = "Review the existing claims before resubmitting."


class IdempotencyConflictError(BatchError):
    code = "IDEMPOTENCY_KEY_CONFLICT"
    message = "This key belongs to a different batch. Use a new idempotency key."
