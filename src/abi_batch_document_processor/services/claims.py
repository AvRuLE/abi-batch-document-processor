import base64
import json
from datetime import datetime, timedelta
from uuid import UUID

from abi_batch_document_processor.data.claims import select_claims, select_document
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.domain import (
    MAX_IDENTIFIER_LENGTH,
    ProviderCode,
    normalize_identifier,
)
from abi_batch_document_processor.services.exceptions import Issue
from abi_batch_document_processor.services.models.search import (
    MAX_CURSOR_LENGTH,
    ClaimCursor,
    ClaimPage,
    ClaimSearch,
)


class SearchValidationError(Exception):
    def __init__(self, issue: Issue) -> None:
        super().__init__(issue.message)
        self.issue = issue


def _encode_cursor(after: ClaimCursor) -> str:
    payload = json.dumps(
        [
            after.submitted_at.isoformat(),
            str(after.batch_id),
            after.provider_code,
            after.external_claim_id,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> ClaimCursor:
    try:
        if len(cursor) > MAX_CURSOR_LENGTH:
            raise ValueError
        payload = base64.b64decode(
            cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True
        )
        values = json.loads(payload.decode())
        if (
            not isinstance(values, list)
            or len(values) != 4
            or not all(isinstance(value, str) for value in values)
        ):
            raise ValueError
        submitted_at, batch_id, provider_code, external_claim_id = values
        after = ClaimCursor(
            submitted_at=datetime.fromisoformat(submitted_at),
            batch_id=UUID(batch_id),
            provider_code=ProviderCode(provider_code),
            external_claim_id=external_claim_id,
        )
        if (
            after.submitted_at.utcoffset() != timedelta(0)
            or not 1 <= len(external_claim_id) <= MAX_IDENTIFIER_LENGTH
            or normalize_identifier(external_claim_id) != external_claim_id
            or _encode_cursor(after) != cursor
        ):
            raise ValueError
    except (ValueError, RecursionError):
        raise SearchValidationError(
            Issue(
                "INVALID_CURSOR",
                "Use a cursor returned by claim search.",
                field="cursor",
            )
        ) from None
    return after


async def search_claims(
    postgres: Postgres, search: ClaimSearch, cursor: str | None
) -> ClaimPage:
    if (
        search.submitted_from is not None
        and search.submitted_to is not None
        and search.submitted_from >= search.submitted_to
    ):
        raise SearchValidationError(
            Issue(
                "INVALID_DATE_RANGE",
                "The end of the submission range must be after its start.",
                field="submitted_to",
            )
        )
    after = _decode_cursor(cursor) if cursor is not None else None

    async with postgres.engine.connect() as connection:
        rows = await select_claims(connection, search, after)
    items = rows[: search.limit]
    if len(rows) <= search.limit:
        return ClaimPage(items, next_cursor=None)

    last = items[-1]
    return ClaimPage(
        items,
        next_cursor=_encode_cursor(
            ClaimCursor(
                last.submitted_at,
                last.batch_id,
                last.provider_code,
                last.external_claim_id,
            )
        ),
    )


async def get_document(postgres: Postgres, claim_id: UUID) -> str | None:
    async with postgres.engine.connect() as connection:
        return await select_document(connection, claim_id)
