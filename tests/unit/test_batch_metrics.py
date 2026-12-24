import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import NamedTuple, Never
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace import TracerProvider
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


class MetricsApi(NamedTuple):
    client: AsyncClient
    ingest: AsyncMock
    exporter: InMemorySpanExporter


class Snapshot(NamedTuple):
    outcomes: dict[str, float]
    measurements: dict[str, float]
    text: str


@pytest.fixture
async def api(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> AsyncIterator[MetricsApi]:
    exporter = InMemorySpanExporter()
    new_provider = Observability._new_provider

    def provider(observability: Observability) -> TracerProvider:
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
        logger.addHandler(caplog.handler)
        try:
            yield MetricsApi(client, ingest, exporter)
        finally:
            logger.removeHandler(caplog.handler)


def receipt(replayed: bool = False) -> BatchReceipt:
    return BatchReceipt(BATCH_ID, 2, datetime(2026, 3, 10, tzinfo=UTC), replayed)


async def scrape(client: AsyncClient) -> Snapshot:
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
    return Snapshot(outcomes, measurements, response.text)


@pytest.mark.parametrize(
    ("result", "status", "outcome"),
    [
        (receipt(), 201, "created"),
        (receipt(replayed=True), 200, "replayed"),
        (BatchValidationError(), 422, "validation_error"),
        (DuplicateClaimsError(), 409, "duplicate_claims"),
        (IdempotencyConflictError(), 409, "idempotency_key_conflict"),
        (
            DBAPIError(
                "INSERT /* private-sql */",
                {"claim": "private-sql-parameter"},
                LockNotAvailable("private database diagnostic"),
            ),
            503,
            "database_unavailable",
        ),
        (RuntimeError("private internal diagnostic"), 500, "internal_error"),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else None,
)
async def test_batch_metrics_record_outcomes_without_exposing_private_data(
    api: MetricsApi,
    caplog: pytest.LogCaptureFixture,
    result: BatchReceipt | Exception,
    status: int,
    outcome: str,
) -> None:
    # Given ingestion returns a receipt or fails.
    client, ingest, exporter = api
    ingest.side_effect = [result]

    # When the client submits the batch.
    response = await client.post(
        f"{BATCHES_PATH}?private-query=value", json=BODY, headers=HEADERS
    )

    # Then the response and redacted telemetry reflect the ingestion outcome.
    assert response.status_code == status
    outcomes, measurements, metrics = await scrape(client)

    assert sum(outcomes.values()) == outcomes[outcome] == 1
    assert measurements == {
        "claims_ingested_total": 2 if outcome == "created" else 0,
        "batch_claim_count_count": 1,
        "batch_claim_count_sum": 2,
    }
    ingest.assert_awaited_once()
    if isinstance(result, DBAPIError):
        assert "Business request failed (DBAPIError)." in caplog.text
    assert_redacted_telemetry(exporter, caplog, metrics)


def assert_redacted_telemetry(
    exporter: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, metrics: str
) -> None:
    spans = exporter.get_finished_spans()
    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == logger.name
    ]
    assert len(spans) == len(events) == 1
    assert all(not span.events for span in spans)
    assert all(event["event"] == "http_request_completed" for event in events)
    telemetry = "\n".join([metrics, caplog.text, *(span.to_json() for span in spans)])
    for private_value in (KEY, str(BATCH_ID), "private", CLAIM["claimant_name"]):
        assert private_value not in telemetry


@pytest.mark.parametrize(
    ("body", "headers", "status", "outcome"),
    [
        (b'{"claims":[]}', {}, 422, "validation_error"),
        (b'{"claims":["private malformed payload"', {}, 400, "malformed_json"),
        (
            b"private plain text payload",
            {"Content-Type": "text/plain"},
            415,
            "unsupported_media_type",
        ),
        (
            b"{}",
            {"Content-Length": str(MAX_BATCH_BODY_BYTES + 1)},
            413,
            "payload_too_large",
        ),
    ],
)
async def test_rejected_submissions_count_outcomes_without_measuring_batch_size(
    api: MetricsApi,
    body: bytes,
    headers: dict[str, str],
    status: int,
    outcome: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given a body or headers that the API rejects before ingestion.
    # When the client submits the request.
    response = await api.client.post(
        BATCHES_PATH,
        content=body,
        headers={**HEADERS, "Content-Type": "application/json", **headers},
    )

    # Then only the rejection outcome is counted and telemetry is redacted.
    assert response.status_code == status
    api.ingest.assert_not_awaited()
    snapshot = await scrape(api.client)
    assert sum(snapshot.outcomes.values()) == snapshot.outcomes[outcome] == 1
    assert not any(snapshot.measurements.values())
    assert_redacted_telemetry(api.exporter, caplog, snapshot.text)


async def test_committed_batch_is_counted_even_if_receipt_construction_fails(
    api: MetricsApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given ingestion commits but receipt construction fails.
    client, ingest, _ = api
    ingest.return_value = receipt()

    def fail_response(*args: object, **kwargs: object) -> Never:
        raise RuntimeError("response construction failed")

    monkeypatch.setattr(batches.BatchReceiptResponse, "model_validate", fail_response)

    # When the client submits the batch.
    response = await client.post(BATCHES_PATH, json=BODY, headers=HEADERS)

    # Then the response fails and metrics still count the committed claims.
    assert response.status_code == 500
    outcomes, measurements, _ = await scrape(client)
    assert outcomes["created"] == 1
    assert outcomes["internal_error"] == 0
    assert measurements["claims_ingested_total"] == 2


async def test_only_the_cancelled_submission_counts_after_a_redirect_and_get(
    api: MetricsApi,
) -> None:
    # Given ingestion will be cancelled if invoked.
    client, ingest, _ = api
    ingest.side_effect = asyncio.CancelledError

    # When the client follows the redirected endpoint and attempts a submission.
    redirect = await client.post(f"{BATCHES_PATH}/", json=BODY, headers=HEADERS)
    assert redirect.status_code == 307
    assert (await client.get(BATCHES_PATH)).status_code == 405
    with pytest.raises(asyncio.CancelledError):
        await client.post(redirect.headers["location"], json=BODY, headers=HEADERS)

    # Then only the cancelled submission contributes to batch metrics.
    outcomes, measurements, _ = await scrape(client)
    assert sum(outcomes.values()) == outcomes["cancelled"] == 1
    assert measurements == {
        "claims_ingested_total": 0,
        "batch_claim_count_count": 1,
        "batch_claim_count_sum": 2,
    }
