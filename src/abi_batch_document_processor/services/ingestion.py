from datetime import UTC, datetime
from uuid import UUID

from abi_batch_document_processor.data.batches import (
    configure_ingestion_transaction,
    get_batch_by_key,
    insert_batch,
    insert_claims,
)
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.services.exceptions import (
    DuplicateClaimsError,
    IdempotencyConflictError,
    Issue,
)
from abi_batch_document_processor.services.fingerprint import fingerprint_batch
from abi_batch_document_processor.services.models.ingestion import (
    BatchInput,
    BatchReceipt,
)
from abi_batch_document_processor.services.validation import validate_batch


async def ingest_batch(
    postgres: Postgres, batch: BatchInput, idempotency_key: UUID
) -> BatchReceipt:
    validate_batch(batch, now=datetime.now(UTC))
    fingerprint = fingerprint_batch(batch)
    # Concurrent writes acquire unique-index locks in the same identity order.
    ordered_claims = sorted(batch.claims, key=lambda claim: claim.key)

    async with postgres.engine.begin() as connection:
        await configure_ingestion_transaction(connection)
        created = await insert_batch(connection, idempotency_key, fingerprint)
        replayed = created is None
        if created is None:
            # A new statement sees the committed row after a concurrent insert wins.
            batch_id, submitted_at, existing_fingerprint = await get_batch_by_key(
                connection, idempotency_key
            )
            if existing_fingerprint != fingerprint:
                raise IdempotencyConflictError()
        else:
            batch_id, submitted_at = created
            inserted_keys = await insert_claims(connection, batch_id, ordered_claims)
            if len(inserted_keys) != len(batch.claims):
                raise DuplicateClaimsError(
                    [
                        Issue(
                            code="CLAIM_ALREADY_EXISTS",
                            message="A claim with this provider and ID already exists.",
                            claim_index=index,
                            field="external_claim_id",
                        )
                        for index, claim in enumerate(batch.claims)
                        if claim.key not in inserted_keys
                    ]
                )

    return BatchReceipt(
        batch_id=batch_id,
        claim_count=len(batch.claims),
        submitted_at=submitted_at.astimezone(UTC),
        replayed=replayed,
    )
