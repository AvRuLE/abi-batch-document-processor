import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from psycopg.errors import LockNotAvailable
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.data.schema import batches, claims
from abi_batch_document_processor.domain import (
    ClaimInput,
    ClaimType,
    Currency,
    ProviderCode,
)
from abi_batch_document_processor.services.exceptions import (
    BatchError,
    DuplicateClaimsError,
    IdempotencyConflictError,
)
from abi_batch_document_processor.services.ingestion import ingest_batch
from abi_batch_document_processor.services.models.ingestion import (
    BatchInput,
    BatchReceipt,
)


def claim(external_id: str, provider: ProviderCode = ProviderCode.AXA) -> ClaimInput:
    return ClaimInput(
        provider_code=provider,
        external_claim_id=external_id,
        policy_number="001",
        claimant_name="Example Claimant",
        claim_type=ClaimType.MOTOR,
        claimed_amount_minor_units=1200,
        currency=Currency.EUR,
        received_at=datetime(2026, 1, 1, tzinfo=UTC),
        document_text="  Document text\n",
    )


async def persisted(
    postgres: Postgres,
) -> tuple[set[UUID], set[tuple[str, str]]]:
    async with postgres.engine.connect() as connection:
        keys = set(await connection.scalars(select(batches.c.idempotency_key)))
        identities = {
            (row.provider_code, row.external_claim_id)
            for row in await connection.execute(
                select(claims.c.provider_code, claims.c.external_claim_id)
            )
        }
    return keys, identities


async def competing_submissions(
    postgres: Postgres,
    first: tuple[BatchInput, UUID],
    second: tuple[BatchInput, UUID],
) -> list[BatchReceipt | BatchError]:
    async def submit(batch: BatchInput, key: UUID) -> BatchReceipt | BatchError:
        try:
            return await ingest_batch(postgres, batch, key)
        except (DuplicateClaimsError, IdempotencyConflictError) as error:
            return error

    async with asyncio.TaskGroup() as tasks:
        async with postgres.engine.begin() as blocker:
            await blocker.execute(text("LOCK TABLE claims IN ACCESS EXCLUSIVE MODE"))
            pending = [
                tasks.create_task(submit(*request)) for request in (first, second)
            ]
            # Wait for both writers to block before releasing the table lock.
            async with postgres.engine.connect() as observer, asyncio.timeout(1.8):
                while True:
                    waiting = await observer.scalar(
                        text(
                            "SELECT count(*) FROM pg_stat_activity "
                            "WHERE datname = current_database() "
                            "AND wait_event_type = 'Lock' "
                            "AND query LIKE 'INSERT INTO %'"
                        )
                    )
                    if waiting == 2:
                        break
                    await observer.rollback()
                    await asyncio.sleep(0.01)
    return [task.result() for task in pending]


async def test_duplicate_claims_roll_back_the_batch_and_release_its_key(
    migrated_app: FastAPI,
) -> None:
    # Given two stored claims and a batch that contains copies of both.
    postgres: Postgres = migrated_app.state.postgres
    existing_key, failed_key = uuid4(), uuid4()
    existing = (claim("old-2", ProviderCode.AVIVA), claim("old-1"))
    await ingest_batch(postgres, BatchInput(existing), existing_key)
    candidate = claim("new")
    other_provider = claim("old-1", ProviderCode.ZURICH)

    # When the batch is submitted.
    with pytest.raises(DuplicateClaimsError) as conflict:
        await ingest_batch(
            postgres,
            BatchInput((existing[0], candidate, other_provider, existing[1])),
            failed_key,
        )

    # Then both duplicates are identified and no new claims are stored.
    assert [
        (issue.claim_index, issue.code, issue.field) for issue in conflict.value.issues
    ] == [
        (0, "CLAIM_ALREADY_EXISTS", "external_claim_id"),
        (3, "CLAIM_ALREADY_EXISTS", "external_claim_id"),
    ]
    assert await persisted(postgres) == (
        {existing_key},
        {item.key for item in existing},
    )

    # When the reviewer resubmits the corrected batch with the same key.
    receipt = await ingest_batch(
        postgres, BatchInput((candidate, other_provider)), failed_key
    )

    # Then both new claims are stored under that key.
    assert receipt.claim_count == 2
    assert not receipt.replayed
    assert await persisted(postgres) == (
        {existing_key, failed_key},
        {item.key for item in (*existing, candidate, other_provider)},
    )


async def test_concurrent_equivalent_batches_share_one_receipt(
    migrated_app: FastAPI,
) -> None:
    # Given the same claims in reverse order under one idempotency key.
    postgres: Postgres = migrated_app.state.postgres
    key = uuid4()
    input_claims = (claim("002"), claim("001"))

    # When both batches are submitted concurrently.
    results = await competing_submissions(
        postgres, (BatchInput(input_claims), key), (BatchInput(input_claims[::-1]), key)
    )

    # Then one batch is stored and the other submission replays its receipt.
    receipts = [result for result in results if isinstance(result, BatchReceipt)]
    assert sorted(receipt.replayed for receipt in receipts) == [False, True]
    assert receipts[0].batch_id == receipts[1].batch_id
    assert receipts[0].submitted_at == receipts[1].submitted_at
    assert receipts[0].claim_count == receipts[1].claim_count == 2
    assert await persisted(postgres) == ({key}, {item.key for item in input_claims})


async def test_concurrent_batches_with_different_claims_cannot_reuse_a_key(
    migrated_app: FastAPI,
) -> None:
    # Given different batches under one idempotency key.
    postgres: Postgres = migrated_app.state.postgres
    key = uuid4()
    shared = claim("shared")
    changed = replace(shared, document_text="  Changed document\n")
    unique_claim = claim("new")
    inputs = (BatchInput((shared,)), BatchInput((changed, unique_claim)))

    # When both batches are submitted concurrently.
    results = await competing_submissions(postgres, (inputs[0], key), (inputs[1], key))

    # Then the second writer gets a key conflict and only the winner is stored.
    winner = next(
        index
        for index, result in enumerate(results)
        if isinstance(result, BatchReceipt)
    )
    assert isinstance(results[1 - winner], IdempotencyConflictError)
    assert await persisted(postgres) == (
        {key},
        {item.key for item in inputs[winner].claims},
    )


async def test_only_one_concurrent_batch_can_commit_overlapping_claims(
    migrated_app: FastAPI,
) -> None:
    # Given two batches with distinct keys and overlapping claims.
    postgres: Postgres = migrated_app.state.postgres
    keys = (uuid4(), uuid4())
    shared = (claim("shared-1"), claim("shared-2"))
    inputs = (
        BatchInput((shared[0], claim("left"), shared[1])),
        BatchInput((shared[1], claim("right"), shared[0])),
    )

    # When both batches are submitted concurrently.
    results = await competing_submissions(
        postgres, (inputs[0], keys[0]), (inputs[1], keys[1])
    )

    # Then one batch commits and the other reports both duplicates.
    winner = next(
        index
        for index, result in enumerate(results)
        if isinstance(result, BatchReceipt)
    )
    rejected = results[1 - winner]
    assert isinstance(rejected, DuplicateClaimsError)
    assert [issue.claim_index for issue in rejected.issues] == [0, 2]
    assert await persisted(postgres) == (
        {keys[winner]},
        {item.key for item in inputs[winner].claims},
    )


async def test_batch_can_retry_with_the_same_key_after_a_lock_timeout(
    migrated_app: FastAPI,
) -> None:
    # Given a batch and an exclusive lock on the claims table.
    postgres: Postgres = migrated_app.state.postgres
    key = uuid4()
    item = claim("new")
    batch = BatchInput((item,))
    async with postgres.engine.begin() as blocker:
        await blocker.execute(text("LOCK TABLE claims IN ACCESS EXCLUSIVE MODE"))

        # When the batch is submitted while the lock is held.
        with pytest.raises(DBAPIError) as unavailable:
            async with asyncio.timeout(5):
                await ingest_batch(postgres, batch, key)

        # Then the write times out without persisting the batch or claims.
        assert isinstance(unavailable.value.orig, LockNotAvailable)
    assert await persisted(postgres) == (set(), set())

    # When the batch is resubmitted after the lock is released.
    receipt = await ingest_batch(postgres, batch, key)

    # Then the retry creates the batch using the original key.
    assert not receipt.replayed
    assert await persisted(postgres) == ({key}, {item.key})
