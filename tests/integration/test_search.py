from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

from abi_batch_document_processor.data.claims import search_claims_statement
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.data.schema import batches, claims
from abi_batch_document_processor.domain import ProviderCode
from abi_batch_document_processor.services.models.search import ClaimCursor, ClaimSearch

CLAIMS_PATH = "/api/v1/claims"
SUBMITTED_AT = datetime(2026, 3, 10, 4, tzinfo=UTC)
DOCUMENT_TEXT = "  Document line one.\r\n\nSecond line — Zürich.  "


@pytest.fixture
async def client(migrated_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=migrated_app), base_url="http://test"
    ) as client:
        yield client


async def insert_batch(
    app: FastAPI,
    batch_id: UUID,
    submitted_at: datetime,
    identities: list[tuple[str, str, str]],
) -> dict[tuple[str, str], UUID]:
    postgres: Postgres = app.state.postgres
    async with postgres.engine.begin() as connection:
        await connection.execute(
            batches.insert().values(
                id=batch_id,
                idempotency_key=uuid4(),
                request_fingerprint=bytes(32),
                created_at=submitted_at,
            )
        )
        result = await connection.execute(
            claims.insert()
            .values(
                [
                    {
                        "batch_id": batch_id,
                        "provider_code": provider,
                        "external_claim_id": external_id,
                        "policy_number": policy,
                        "claimant_name": "Example Claimant",
                        "claim_type": "MOTOR",
                        "claimed_amount_minor_units": 145,
                        "currency": "EUR",
                        "received_at": SUBMITTED_AT,
                        "document_text": DOCUMENT_TEXT,
                    }
                    for provider, external_id, policy in identities
                ]
            )
            .returning(claims.c.provider_code, claims.c.external_claim_id, claims.c.id)
        )
        return {(row.provider_code, row.external_claim_id): row.id for row in result}


async def test_claim_cursor_keeps_its_order_when_a_newer_batch_arrives(
    migrated_app: FastAPI, client: AsyncClient
) -> None:
    # Given stored batches with tied and distinct submission times.
    id_with_max_unicode = "🚗" * 128
    await insert_batch(
        migrated_app,
        UUID(int=2),
        SUBMITTED_AT,
        [
            ("ZURICH", "002", "P1"),
            ("AXA", id_with_max_unicode, "P1"),
            ("AXA", "000", "P2"),
        ],
    )
    await insert_batch(
        migrated_app,
        UUID(int=1),
        SUBMITTED_AT,
        [("AIG", "001", "P1"), ("ALLIANZ", "002", "P2")],
    )
    await insert_batch(
        migrated_app,
        UUID(int=3),
        SUBMITTED_AT - timedelta(days=1),
        [("AIG", "003", "P1")],
    )

    # When a reviewer pages through results while a newer batch arrives.
    cursor = None
    observed: list[tuple[str, str]] = []
    for index in range(3):
        params = {"limit": "2"}
        if cursor is not None:
            params["cursor"] = cursor
        response = await client.get(CLAIMS_PATH, params=params)
        assert response.status_code == 200
        page = response.json()
        assert len(page["items"]) == 2
        observed.extend(
            (item["provider_code"], item["external_claim_id"]) for item in page["items"]
        )
        cursor = page["next_cursor"]
        assert page["has_more"] is (index < 2)
        assert (cursor is not None) is page["has_more"]

        if index == 0:
            await insert_batch(
                migrated_app,
                UUID(int=4),
                SUBMITTED_AT + timedelta(days=1),
                [("AXA", "999", "P1")],
            )

    # Then the traversal returns every original claim in order.
    assert observed == [
        ("AXA", "000"),
        ("AXA", id_with_max_unicode),
        ("ZURICH", "002"),
        ("AIG", "001"),
        ("ALLIANZ", "002"),
        ("AIG", "003"),
    ]
    # When the reviewer starts a new search.
    first_page = await client.get(CLAIMS_PATH, params={"limit": 1})

    # Then the new batch appears first.
    assert first_page.json()["items"][0]["external_claim_id"] == "999"


@pytest.fixture
async def search_claim_id(migrated_app: FastAPI) -> UUID:
    batch = UUID(int=1)
    ids = await insert_batch(
        migrated_app,
        batch,
        SUBMITTED_AT,
        [("AXA", "000-X", "P.a"), ("AIG", "000-X", "P.b")],
    )
    await insert_batch(
        migrated_app,
        UUID(int=2),
        SUBMITTED_AT + timedelta(days=1),
        [("AXA", "000-x", "P.a")],
    )
    await insert_batch(
        migrated_app,
        UUID(int=3),
        SUBMITTED_AT - timedelta(microseconds=1),
        [("ZURICH", "000-X", "P.a")],
    )

    return ids["AXA", "000-X"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"policy_number": "p.a"}, []),
        ({"external_claim_id": "000-X"}, ["AIG", "AXA", "ZURICH"]),
        ({"external_claim_id": "000-x"}, ["AXA"]),
        ({"policy_number": "P.a"}, ["AXA", "AXA", "ZURICH"]),
        ({"provider_code": "AXA"}, ["AXA", "AXA"]),
        ({"batch_id": str(UUID(int=1)), "limit": "100"}, ["AIG", "AXA"]),
        ({"submitted_to": "2026-03-10T04:00:00Z"}, ["ZURICH"]),
        ({"submitted_from": "2026-03-11T04:00:00Z"}, ["AXA"]),
        ({"batch_id": str(UUID(int=999))}, []),
    ],
    ids=[
        "policy-is-case-sensitive",
        "shared-external-id",
        "external-id-is-case-sensitive",
        "exact-policy",
        "exact-provider",
        "exact-batch",
        "exclusive-upper-time-bound",
        "inclusive-lower-time-bound",
        "missing-batch",
    ],
)
async def test_claim_search_returns_only_exact_filter_matches(
    client: AsyncClient,
    search_claim_id: UUID,
    filters: dict[str, str],
    expected: list[str],
) -> None:
    # Given stored claims with distinct identifiers, batches, and submission times.

    # When the reviewer searches with an exact filter.
    response = await client.get(CLAIMS_PATH, params=filters)

    # Then only matching claim metadata is returned.
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["provider_code"] for item in items] == expected
    assert all("document_text" not in item for item in items)


async def test_combined_filters_find_claim_metadata_and_document_is_read_separately(
    client: AsyncClient, search_claim_id: UUID
) -> None:
    # Given a stored claim that matches every filter.
    claim_id = str(search_claim_id)

    # When the reviewer searches with combined filters and extra whitespace.
    response = await client.get(
        CLAIMS_PATH,
        params={
            "provider_code": " axa ",
            "external_claim_id": " 000-X ",
            "policy_number": " P.a ",
            "submitted_from": "2026-03-10T04:00:00+00:00",
            "submitted_to": "2026-03-11T04:00:00Z",
        },
    )

    # Then only the matching claim's metadata is returned without caching.
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    page = response.json()
    assert page == {
        "items": [
            {
                "id": claim_id,
                "batch_id": str(UUID(int=1)),
                "submitted_at": "2026-03-10T04:00:00Z",
                "created_at": page["items"][0]["created_at"],
                "provider_code": "AXA",
                "external_claim_id": "000-X",
                "policy_number": "P.a",
                "claimant_name": "Example Claimant",
                "claim_type": "MOTOR",
                "claimed_amount_minor_units": 145,
                "currency": "EUR",
                "received_at": "2026-03-10T04:00:00Z",
                "status": "in_progress",
            }
        ],
        "has_more": False,
        "next_cursor": None,
    }
    assert page["items"][0]["created_at"].endswith("Z")

    # When the reviewer requests the matching claim's document.
    document = await client.get(f"{CLAIMS_PATH}/{claim_id}/document")

    # Then its original formatting is preserved without caching.
    assert document.status_code == 200
    assert document.headers["Cache-Control"] == "no-store"
    assert document.json() == {"claim_id": claim_id, "document_text": DOCUMENT_TEXT}

    # When the reviewer requests a missing claim's document.
    missing_id = UUID(int=999)
    missing = await client.get(f"{CLAIMS_PATH}/{missing_id}/document")

    # Then the response identifies the error without revealing the ID.
    assert missing.status_code == 404
    assert missing.json()["code"] == "CLAIM_NOT_FOUND"
    assert missing.json()["errors"] == []
    assert str(missing_id) not in missing.text


@pytest.mark.parametrize(
    ("params", "error_field"),
    [
        ({"cursor": "customer-private+!"}, "cursor"),
        ({"cursor": ""}, "cursor"),
        ({"cursor": "W10"}, "cursor"),
        ({"cursor": "A" * 1025}, "cursor"),
        ({"cursor": "WyJYIiwiWSIsIloiLCJWIl0"}, "cursor"),
        ({"limit": "0"}, "limit"),
        ({"limit": "101"}, "limit"),
        ({"limit": "2.5"}, "limit"),
        ({"batch_id": "invalid"}, "batch_id"),
        ({"provider_code": "private-provider"}, "provider_code"),
        ({"external_claim_id": "a\x00b"}, "external_claim_id"),
        ({"policy_number": "  "}, "policy_number"),
        ({"submitted_from": "2026-03-10T04:00:00"}, "submitted_from"),
        ({"submitted_from": "2026-03-10T04:00:00-03:00"}, "submitted_from"),
        (
            {
                "submitted_from": "2026-03-11T04:00:00Z",
                "submitted_to": "2026-03-10T04:00:00Z",
            },
            "submitted_to",
        ),
        (
            {
                "submitted_from": "2026-03-10T04:00:00Z",
                "submitted_to": "2026-03-10T04:00:00Z",
            },
            "submitted_to",
        ),
    ],
    ids=[
        "invalid-cursor-characters",
        "empty-cursor",
        "empty-cursor-list",
        "oversized-cursor",
        "invalid-cursor-values",
        "zero-limit",
        "limit-over-maximum",
        "fractional-limit",
        "invalid-batch-id",
        "unknown-provider",
        "external-id-with-nul",
        "blank-policy",
        "timestamp-without-timezone",
        "timestamp-with-non-utc-offset",
        "reversed-time-range",
        "empty-time-range",
    ],
)
async def test_invalid_search_parameters_report_the_field_without_echoing_its_value(
    client: AsyncClient, params: dict[str, str], error_field: str
) -> None:
    # Given invalid search parameters.

    # When a reviewer searches with those parameters.
    response = await client.get(CLAIMS_PATH, params=params)

    # Then the invalid field is identified and private values are omitted.
    assert response.status_code == 422
    error = response.json()
    assert error["code"] == "VALIDATION_ERROR"
    assert error["errors"][0]["field"] == error_field
    assert "private" not in response.text
    assert "2026-03" not in response.text


async def test_claim_search_uses_indexes_and_omits_documents_at_scale(
    migrated_app: FastAPI,
) -> None:
    # Given a populated database with current planner statistics.
    postgres: Postgres = migrated_app.state.postgres
    selected_batch = UUID(int=501)
    selected_external_id = f"{selected_batch}-1"
    async with postgres.engine.begin() as connection:
        await connection.execute(
            text("""
                INSERT INTO batches (
                    id, idempotency_key, request_fingerprint, created_at
                )
                SELECT lpad(to_hex(n), 32, '0')::uuid, gen_random_uuid(),
                       decode(repeat('00', 32), 'hex'),
                       timestamptz '2026-03-10 04:00:00+00' + n * interval '1 minute'
                FROM generate_series(1, 5000) AS series(n)
            """)
        )
        await connection.execute(
            text("""
                INSERT INTO claims (
                    batch_id, provider_code, external_claim_id, policy_number,
                    claimant_name, claim_type, claimed_amount_minor_units, currency,
                    received_at, document_text
                )
                SELECT id, 'AXA', id || '-' || slot, 'p-' || id || '-' || slot,
                       'Test Person', 'MOTOR', 500, 'EUR', created_at,
                       repeat('sample document ', 200)
                FROM batches CROSS JOIN generate_series(1, 5) AS slots(slot)
            """)
        )
        await connection.execute(text("ANALYZE batches"))
        await connection.execute(text("ANALYZE claims"))
        cursor = ClaimCursor(
            submitted_at=SUBMITTED_AT + timedelta(minutes=501),
            batch_id=selected_batch,
            provider_code=ProviderCode.AXA,
            external_claim_id=selected_external_id,
        )
        for filters, after, required_index in (
            (ClaimSearch(), None, "ix_batches_created_at_id"),
            (ClaimSearch(), cursor, "ix_batches_created_at_id"),
            (ClaimSearch(batch_id=selected_batch), None, "ix_claims_batch_id"),
            (
                ClaimSearch(external_claim_id=selected_external_id),
                None,
                "ix_claims_external_claim_id",
            ),
            (
                ClaimSearch(policy_number=f"p-{selected_external_id}"),
                None,
                "ix_claims_policy_number",
            ),
        ):
            # When PostgreSQL executes the search with these filters.
            statement = search_claims_statement(filters, after)
            sql = str(
                statement.compile(
                    dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
                )
            )
            plan = (
                await connection.execute(
                    text(f"EXPLAIN (ANALYZE, BUFFERS, VERBOSE, FORMAT JSON) {sql}")
                )
            ).scalar_one()

            # Then the plan uses the expected index and leaves out document text.
            root = plan[0]["Plan"]
            assert "claims.document_text" not in root["Output"]
            assert 0 < root["Actual Rows"] <= filters.limit + 1
            remaining = [root]
            index_scans = []
            while remaining:
                node = remaining.pop()
                remaining.extend(node.get("Plans", []))
                if node.get("Index Name") == required_index:
                    index_scans.append(node)
            assert index_scans, plan
            if after is not None:
                assert any("ROW(" in scan.get("Index Cond", "") for scan in index_scans)
