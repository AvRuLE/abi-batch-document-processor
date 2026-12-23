from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from abi_batch_document_processor.data.schema import batches, claims
from abi_batch_document_processor.domain import ClaimIdentity, ClaimInput


@dataclass(frozen=True)
class InsertedBatch:
    batch_id: UUID
    submitted_at: datetime


@dataclass(frozen=True)
class ExistingBatch:
    batch_id: UUID
    submitted_at: datetime
    request_fingerprint: bytes


async def configure_ingestion_transaction(connection: AsyncConnection) -> None:
    await connection.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
    await connection.execute(text("SET LOCAL lock_timeout = '2s'"))


async def insert_batch(
    connection: AsyncConnection, idempotency_key: UUID, fingerprint: bytes
) -> InsertedBatch | None:
    statement = (
        insert(batches)
        .values(idempotency_key=idempotency_key, request_fingerprint=fingerprint)
        .on_conflict_do_nothing(index_elements=[batches.c.idempotency_key])
        .returning(batches.c.id, batches.c.created_at)
    )
    row = (await connection.execute(statement)).one_or_none()
    if row is None:
        return None
    return InsertedBatch(batch_id=row.id, submitted_at=row.created_at)


async def get_batch_by_key(
    connection: AsyncConnection, idempotency_key: UUID
) -> ExistingBatch:
    statement = select(
        batches.c.id, batches.c.created_at, batches.c.request_fingerprint
    ).where(batches.c.idempotency_key == idempotency_key)
    row = (await connection.execute(statement)).one()
    return ExistingBatch(
        batch_id=row.id,
        submitted_at=row.created_at,
        request_fingerprint=row.request_fingerprint,
    )


async def insert_claims(
    connection: AsyncConnection, batch_id: UUID, ordered_claims: Sequence[ClaimInput]
) -> set[ClaimIdentity]:
    statement = (
        insert(claims)
        .values(
            [
                {
                    "batch_id": batch_id,
                    "provider_code": claim.provider_code,
                    "external_claim_id": claim.external_claim_id,
                    "policy_number": claim.policy_number,
                    "claimant_name": claim.claimant_name,
                    "claim_type": claim.claim_type,
                    "claimed_amount_minor_units": claim.claimed_amount_minor_units,
                    "currency": claim.currency,
                    "received_at": claim.received_at,
                    "document_text": claim.document_text,
                }
                for claim in ordered_claims
            ]
        )
        .on_conflict_do_nothing(
            index_elements=[claims.c.provider_code, claims.c.external_claim_id]
        )
        .returning(claims.c.provider_code, claims.c.external_claim_id)
    )
    return {
        ClaimIdentity(
            provider_code=row.provider_code, external_claim_id=row.external_claim_id
        )
        for row in await connection.execute(statement)
    }
