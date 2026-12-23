from datetime import UTC
from typing import Any
from uuid import UUID

from sqlalchemy import Select, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection

from abi_batch_document_processor.data.schema import batches, claims
from abi_batch_document_processor.domain import (
    ClaimStatus,
    ClaimType,
    Currency,
    ProviderCode,
)
from abi_batch_document_processor.services.models.search import (
    ClaimCursor,
    ClaimSearch,
    ClaimSummary,
)


def search_claims_statement(
    search: ClaimSearch, after: ClaimCursor | None
) -> Select[Any]:
    statement = select(
        claims.c.id,
        claims.c.batch_id,
        batches.c.created_at.label("submitted_at"),
        claims.c.created_at,
        claims.c.provider_code,
        claims.c.external_claim_id,
        claims.c.policy_number,
        claims.c.claimant_name,
        claims.c.claim_type,
        claims.c.claimed_amount_minor_units,
        claims.c.currency,
        claims.c.received_at,
        claims.c.status,
    ).select_from(batches.join(claims, batches.c.id == claims.c.batch_id))

    for column, value in (
        (claims.c.batch_id, search.batch_id),
        (claims.c.provider_code, search.provider_code),
        (claims.c.external_claim_id, search.external_claim_id),
        (claims.c.policy_number, search.policy_number),
    ):
        if value is not None:
            statement = statement.where(column == value)

    if search.submitted_from is not None:
        statement = statement.where(batches.c.created_at >= search.submitted_from)
    if search.submitted_to is not None:
        statement = statement.where(batches.c.created_at < search.submitted_to)

    if after is not None:
        batch_key = tuple_(batches.c.created_at, batches.c.id)
        batch_bound = tuple_(literal(after.submitted_at), literal(after.batch_id))
        claim_key = tuple_(claims.c.provider_code, claims.c.external_claim_id)
        # Keep the batch bound independent so PostgreSQL can seek on the batch index.
        statement = statement.where(
            batch_key <= batch_bound,
            or_(
                batch_key < batch_bound,
                claim_key > (after.provider_code, after.external_claim_id),
            ),
        )

    return statement.order_by(
        batches.c.created_at.desc(),
        batches.c.id.desc(),
        claims.c.provider_code,
        claims.c.external_claim_id,
    ).limit(search.limit + 1)


async def select_claims(
    connection: AsyncConnection, search: ClaimSearch, after: ClaimCursor | None
) -> tuple[ClaimSummary, ...]:
    rows = await connection.execute(search_claims_statement(search, after))
    return tuple(
        ClaimSummary(
            id=row.id,
            batch_id=row.batch_id,
            submitted_at=row.submitted_at.astimezone(UTC),
            created_at=row.created_at.astimezone(UTC),
            provider_code=ProviderCode(row.provider_code),
            external_claim_id=row.external_claim_id,
            policy_number=row.policy_number,
            claimant_name=row.claimant_name,
            claim_type=ClaimType(row.claim_type),
            claimed_amount_minor_units=row.claimed_amount_minor_units,
            currency=Currency(row.currency),
            received_at=row.received_at.astimezone(UTC),
            status=ClaimStatus(row.status),
        )
        for row in rows
    )


async def select_document(connection: AsyncConnection, claim_id: UUID) -> str | None:
    statement = select(claims.c.document_text).where(claims.c.id == claim_id)
    row = (await connection.execute(statement)).one_or_none()
    return str(row.document_text) if row is not None else None
