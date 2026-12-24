from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from abi_batch_document_processor.api.dependencies import BATCHES_PATH, CLAIMS_PATH


def claim(number: int) -> dict[str, object]:
    return {
        "provider_code": "AXA",
        "external_claim_id": f"claim-{number:03}",
        "policy_number": "example-policy",
        "claimant_name": "Example Claimant",
        "claim_type": "MOTOR",
        "claimed_amount_minor_units": 123,
        "currency": "EUR",
        "received_at": "2026-03-10T12:00:00Z",
        "document_text": "Example document\n",
    }


async def test_batch_submissions_report_outcomes_without_double_counting_claims(
    migrated_app: FastAPI,
) -> None:
    # Given an empty database and a batch at the claim limit.
    original = [claim(number) for number in range(100)]
    key = {"Idempotency-Key": str(uuid4())}
    failed_key = {"Idempotency-Key": str(uuid4())}
    async with AsyncClient(
        transport=ASGITransport(app=migrated_app), base_url="http://test"
    ) as client:
        # When the batch is submitted.
        created = await client.post(
            BATCHES_PATH, json={"claims": original}, headers=key
        )

        # Then it is stored and counted in the metrics.
        assert created.status_code == 201
        receipt = created.json()
        assert receipt["claim_count"] == 100
        assert receipt["replayed"] is False
        assert receipt["submitted_at"].endswith("Z")
        committed = await client.get("/metrics")
        assert committed.status_code == 200
        assert 'batch_submissions_total{outcome="created"} 1.0\n' in committed.text
        assert "claims_ingested_total 100.0\n" in committed.text
        assert "batch_claim_count_count 1.0\n" in committed.text

        # When the same claims are resubmitted in reverse order.
        replay = await client.post(
            BATCHES_PATH, json={"claims": original[::-1]}, headers=key
        )

        # Then the original receipt is replayed.
        assert replay.status_code == 200
        assert replay.json() == {**receipt, "replayed": True}

        # When a new batch includes a stored claim.
        fresh_claim = claim(100)
        duplicate = await client.post(
            BATCHES_PATH,
            json={"claims": [fresh_claim, original[0]]},
            headers=failed_key,
        )

        # Then the stored claim is identified as a duplicate.
        assert duplicate.status_code == 409
        failure = duplicate.json()
        assert failure["code"] == "DUPLICATE_CLAIMS"
        assert [issue["claim_index"] for issue in failure["errors"]] == [1]
        # When a different payload is submitted under the original key.
        key_conflict = await client.post(
            BATCHES_PATH, json={"claims": [fresh_claim]}, headers=key
        )

        # Then the key conflict is reported.
        assert key_conflict.status_code == 409
        assert key_conflict.json()["code"] == "IDEMPOTENCY_KEY_CONFLICT"

        # Then only the original batch's claims remain, with one metric per outcome.
        rolled_back = await client.get(
            CLAIMS_PATH, params={"external_claim_id": fresh_claim["external_claim_id"]}
        )
        assert rolled_back.status_code == 200
        assert rolled_back.json()["items"] == []
        listing = await client.get(
            CLAIMS_PATH, params={"batch_id": receipt["batch_id"], "limit": 100}
        )
        assert listing.status_code == 200
        page = listing.json()
        assert page["has_more"] is False
        assert [item["external_claim_id"] for item in page["items"]] == [
            item["external_claim_id"] for item in original
        ]
        assert {item["submitted_at"] for item in page["items"]} == {
            receipt["submitted_at"]
        }

        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        for outcome in (
            "created",
            "replayed",
            "duplicate_claims",
            "idempotency_key_conflict",
        ):
            assert (
                f'batch_submissions_total{{outcome="{outcome}"}} 1.0\n' in metrics.text
            )
        assert "claims_ingested_total 100.0\n" in metrics.text
        assert "batch_claim_count_count 4.0\n" in metrics.text
        assert "batch_claim_count_sum 203.0\n" in metrics.text

        # When the corrected claim is submitted under the rolled-back key.
        recovered = await client.post(
            BATCHES_PATH, json={"claims": [fresh_claim]}, headers=failed_key
        )

        # Then the claim is stored and counted as a new submission.
        assert recovered.status_code == 201
        metrics = await client.get("/metrics")
        assert 'batch_submissions_total{outcome="created"} 2.0\n' in metrics.text
        assert "claims_ingested_total 101.0\n" in metrics.text
