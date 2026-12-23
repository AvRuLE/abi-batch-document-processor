from datetime import UTC, datetime
from uuid import UUID

from abi_batch_document_processor.data.batches import (
    ExistingBatch,
    InsertedBatch,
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
        # The unique index makes same-key inserts wait for the first transaction.
        # A commit triggers replay checks. A rollback lets this insert proceed.
        created = await insert_batch(connection, idempotency_key, fingerprint)
        replayed = created is None
        stored_batch: ExistingBatch | InsertedBatch
        if created is None:
            # A new statement sees the committed row after a concurrent insert wins.
            existing = await get_batch_by_key(connection, idempotency_key)
            if existing.request_fingerprint != fingerprint:
                raise IdempotencyConflictError()
            stored_batch = existing
        else:
            stored_batch = created
            inserted_identities = await insert_claims(
                connection, created.batch_id, ordered_claims
            )
            if len(inserted_identities) != len(batch.claims):
                raise DuplicateClaimsError(
                    [
                        Issue(
                            code="CLAIM_ALREADY_EXISTS",
                            message="A claim with this provider and ID already exists.",
                            claim_index=index,
                            field="external_claim_id",
                        )
                        for index, claim in enumerate(batch.claims)
                        if claim.key not in inserted_identities
                    ]
                )

    return BatchReceipt(
        batch_id=stored_batch.batch_id,
        claim_count=len(batch.claims),
        submitted_at=stored_batch.submitted_at.astimezone(UTC),
        replayed=replayed,
    )
