import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client.parser import text_string_to_metric_families
from psycopg.errors import LockNotAvailable
from sqlalchemy.exc import DBAPIError

from abi_batch_document_processor.api.dependencies import BATCHES_PATH, get_postgres
from abi_batch_document_processor.api.routes import batches
from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.main import create_app
from abi_batch_document_processor.middleware.request_size import MAX_BATCH_BODY_BYTES
from abi_batch_document_processor.middleware.request_telemetry import logger
from abi_batch_document_processor.observability import Observability
from abi_batch_document_processor.services.exceptions import (
    BatchValidationError,
    DuplicateClaimsError,
    IdempotencyConflictError,
)
from abi_batch_document_processor.services.models.ingestion import BatchReceipt

KEY = str(uuid4())
BATCH_ID = uuid4()
HEADERS = {"Idempotency-Key": KEY}
CLAIM = {
    "provider_code": "AXA",
    "external_claim_id": "private-claim-id",
    "policy_number": "private-policy-id",
    "claimant_name": "Private Claimant Name",
    "claim_type": "MOTOR",
    "claimed_amount_minor_units": 123,
    "currency": "EUR",
    "received_at": "2026-03-10T12:00:00Z",
    "document_text": "private document text",
}
BODY = {"claims": [CLAIM, {**CLAIM, "external_claim_id": "private-second-claim"}]}


@pytest.fixture
async def api(monkeypatch):
    exporter = InMemorySpanExporter()
    new_provider = Observability._new_provider

    def provider(observability):
        result = new_provider(observability)
        result.add_span_processor(SimpleSpanProcessor(exporter))
        return result

    monkeypatch.setattr(Observability, "_new_provider", provider)
    app = create_app(
        Settings(
            _env_file=None,
            app_env="local",
            metrics_enabled=True,
            otel_traces_sampler_arg=1,
        )
    )
    app.dependency_overrides[get_postgres] = object
    ingest = AsyncMock()
    monkeypatch.setattr(batches, "ingest_batch", ingest)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, ingest, exporter


def receipt(replayed=False):
    return BatchReceipt(BATCH_ID, 2, datetime(2026, 3, 10, tzinfo=UTC), replayed)


async def scrape(client):
    response = await client.get("/metrics")
    assert response.status_code == 200
    samples = [
        sample
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    ]
    outcomes = {
        sample.labels["outcome"]: sample.value
        for sample in samples
        if sample.name == "batch_submissions_total"
    }
    measurements = {
        sample.name: sample.value
        for sample in samples
        if sample.name
        in {"claims_ingested_total", "batch_claim_count_count", "batch_claim_count_sum"}
    }
    return outcomes, measurements, response.text


async def test_batch_outcomes_and_telemetry_redaction(api, caplog):
    client, ingest, exporter = api
    ingest.side_effect = [
        receipt(),
        receipt(replayed=True),
        BatchValidationError(),
        DuplicateClaimsError(),
        IdempotencyConflictError(),
        DBAPIError(
            "INSERT /* private-sql */",
            {"claim": "private-sql-parameter"},
            LockNotAvailable("private database diagnostic"),
        ),
        RuntimeError("private internal diagnostic"),
    ]
    logger.addHandler(caplog.handler)
    try:
        for status in (201, 200, 422, 409, 409, 503, 500):
            response = await client.post(
                f"{BATCHES_PATH}?private-query=value", json=BODY, headers=HEADERS
            )
            assert response.status_code == status
        response = await client.post(BATCHES_PATH, json={"claims": []}, headers=HEADERS)
        assert response.status_code == 422
        response = await client.post(
            BATCHES_PATH,
            content=b'{"claims":["private malformed payload"',
            headers={**HEADERS, "Content-Type": "application/json"},
        )
        assert response.status_code == 400
        response = await client.post(
            BATCHES_PATH,
            content=b"private plain text payload",
            headers={**HEADERS, "Content-Type": "text/plain"},
        )
        assert response.status_code == 415
        response = await client.post(
            BATCHES_PATH,
            json=BODY,
            headers={**HEADERS, "Content-Length": str(MAX_BATCH_BODY_BYTES + 1)},
        )
        assert response.status_code == 413
        outcomes, measurements, metrics = await scrape(client)
    finally:
        logger.removeHandler(caplog.handler)

    assert outcomes == {
        "created": 1,
        "replayed": 1,
        "malformed_json": 1,
        "payload_too_large": 1,
        "unsupported_media_type": 1,
        "validation_error": 2,
        "duplicate_claims": 1,
        "idempotency_key_conflict": 1,
        "database_unavailable": 1,
        "internal_error": 1,
        "cancelled": 0,
        "unclassified": 0,
    }
    assert measurements == {
        "claims_ingested_total": 2,
        "batch_claim_count_count": 7,
        "batch_claim_count_sum": 14,
    }
    assert ingest.await_count == 7
    spans = exporter.get_finished_spans()
    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == logger.name
    ]
    assert len(spans) == len(events) == 11
    assert all(not span.events for span in spans)
    assert all(event["event"] == "http_request_completed" for event in events)
    assert "Business request failed (DBAPIError)." in caplog.text
    telemetry = "\n".join([metrics, caplog.text, *(span.to_json() for span in spans)])
    for private_value in (KEY, str(BATCH_ID), "private", CLAIM["claimant_name"]):
        assert private_value not in telemetry


async def test_committed_outcome_survives_response_failure(api, monkeypatch):
    client, ingest, _ = api
    ingest.return_value = receipt()

    def fail_response(*args, **kwargs):
        raise RuntimeError("response construction failed")

    monkeypatch.setattr(batches.BatchReceiptResponse, "model_validate", fail_response)
    response = await client.post(BATCHES_PATH, json=BODY, headers=HEADERS)
    assert response.status_code == 500
    outcomes, measurements, _ = await scrape(client)
    assert outcomes["created"] == 1
    assert outcomes["internal_error"] == 0
    assert measurements["claims_ingested_total"] == 2


async def test_redirect_and_cancelled_submission(api):
    client, ingest, _ = api
    ingest.side_effect = asyncio.CancelledError
    redirect = await client.post(f"{BATCHES_PATH}/", json=BODY, headers=HEADERS)
    assert redirect.status_code == 307
    assert (await client.get(BATCHES_PATH)).status_code == 405
    with pytest.raises(asyncio.CancelledError):
        await client.post(redirect.headers["location"], json=BODY, headers=HEADERS)

    outcomes, measurements, _ = await scrape(client)
    assert sum(outcomes.values()) == outcomes["cancelled"] == 1
    assert measurements == {
        "claims_ingested_total": 0,
        "batch_claim_count_count": 1,
        "batch_claim_count_sum": 2,
    }
