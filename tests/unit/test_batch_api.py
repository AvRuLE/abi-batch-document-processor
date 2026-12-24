import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, NamedTuple
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from psycopg.errors import LockNotAvailable
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from abi_batch_document_processor.api.dependencies import get_postgres
from abi_batch_document_processor.api.routes import batches
from abi_batch_document_processor.main import create_app
from abi_batch_document_processor.middleware.request_size import MAX_BATCH_BODY_BYTES
from abi_batch_document_processor.services.exceptions import (
    BatchError,
    BatchValidationError,
    DuplicateClaimsError,
    IdempotencyConflictError,
    Issue,
)
from abi_batch_document_processor.services.models.ingestion import BatchReceipt

PATH = "/api/v1/batches"
ORIGIN = "https://review.example.com"
KEY = uuid4()
BATCH_ID = uuid4()
SUBMITTED_AT = datetime(2026, 12, 23, 12, tzinfo=UTC)
HEADERS = {"Idempotency-Key": str(KEY), "Origin": ORIGIN}
VALID_BODY = {
    "claims": [
        {
            "provider_code": " axa ",
            "external_claim_id": " 001 ",
            "policy_number": "P-001",
            "claimant_name": "Private Name",
            "claim_type": "MOTOR",
            "claimed_amount_minor_units": 123,
            "currency": "EUR",
            "received_at": "2026-12-23T12:00:00Z",
            "document_text": "private document",
        }
    ]
}


class ApiFixture(NamedTuple):
    client: AsyncClient
    ingest: AsyncMock
    postgres: object


@pytest.fixture
async def api(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[ApiFixture]:
    monkeypatch.setenv("APP_ENV", "local")
    app = create_app()
    postgres = object()
    app.dependency_overrides[get_postgres] = lambda: postgres
    ingest = AsyncMock(return_value=BatchReceipt(BATCH_ID, 1, SUBMITTED_AT, False))
    monkeypatch.setattr(batches, "ingest_batch", ingest)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield ApiFixture(client, ingest, postgres)


@pytest.mark.parametrize(("replayed", "status"), [(False, 201), (True, 200)])
async def test_batch_submission_normalizes_claims_and_returns_a_receipt(
    api: ApiFixture, replayed: bool, status: int
) -> None:
    # Given ingestion returns a fresh or replayed receipt.
    client, ingest, postgres = api
    ingest.return_value = BatchReceipt(BATCH_ID, 1, SUBMITTED_AT, replayed)

    # When a valid batch is submitted.
    response = await client.post(PATH, json=VALID_BODY, headers=HEADERS)

    # Then the response and ingestion input match the batch contract.
    assert response.status_code == status
    assert response.json() == {
        "batch_id": str(BATCH_ID),
        "claim_count": 1,
        "submitted_at": "2026-12-23T12:00:00Z",
        "replayed": replayed,
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["X-Request-ID"]
    ingest.assert_awaited_once()
    assert ingest.await_args is not None
    actual_postgres, body, key = ingest.await_args.args
    assert actual_postgres is postgres
    assert key == KEY
    (claim,) = body.claims
    assert claim.provider_code == "AXA"
    assert claim.external_claim_id == "001"
    assert claim.document_text == "private document"


class UnregisteredBatchConflict(BatchError):
    code = "BATCH_CONFLICT"
    message = "Retry with a different batch."


@pytest.mark.parametrize(
    ("exception", "status", "code", "has_issue"),
    [
        (
            BatchValidationError(
                [Issue("FUTURE_TIMESTAMP", "Check time.", 0, "received_at")]
            ),
            422,
            "VALIDATION_ERROR",
            True,
        ),
        (
            DuplicateClaimsError(
                [Issue("CLAIM_ALREADY_EXISTS", "Review the existing claim.", 0)]
            ),
            409,
            "DUPLICATE_CLAIMS",
            True,
        ),
        (UnregisteredBatchConflict(), 409, "BATCH_CONFLICT", False),
        (IdempotencyConflictError(), 409, "IDEMPOTENCY_KEY_CONFLICT", False),
        (PoolTimeout("sensitive exception"), 503, "DATABASE_UNAVAILABLE", False),
        (
            DBAPIError(
                "INSERT sensitive value", {}, LockNotAvailable("sensitive lock")
            ),
            503,
            "DATABASE_UNAVAILABLE",
            False,
        ),
        (RuntimeError("sensitive exception"), 500, "INTERNAL_ERROR", False),
    ],
)
async def test_ingestion_failures_return_safe_errors_and_logs(
    api: ApiFixture,
    caplog: pytest.LogCaptureFixture,
    exception: Exception,
    status: int,
    code: str,
    has_issue: bool,
) -> None:
    # Given ingestion raises a business or unexpected error.
    client, ingest, _ = api
    ingest.side_effect = exception

    # When the client submits a valid batch.
    with caplog.at_level(logging.ERROR):
        response = await client.post(PATH, json=VALID_BODY, headers=HEADERS)

    # Then the response maps the error and sensitive values stay out of logs.
    assert response.status_code == status
    assert response.json()["code"] == code
    if isinstance(exception, BatchError):
        assert response.json()["message"] == exception.message
    assert bool(response.json()["errors"]) is has_issue
    if has_issue:
        assert response.json()["errors"][0]["claim_index"] == 0
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["X-Request-ID"]
    for secret in ("sensitive", str(KEY), "private document", "Private Name"):
        assert secret not in response.text
        assert secret not in caplog.text


@pytest.mark.parametrize("body", [b"", b'{"claims": ["private document"', b"\xff"])
async def test_malformed_json_returns_bad_request_before_ingestion(
    api: ApiFixture, body: bytes
) -> None:
    # Given an empty or malformed JSON body.
    client, ingest, _ = api

    # When the client submits it.
    response = await client.post(
        PATH, content=body, headers={**HEADERS, "Content-Type": "application/json"}
    )

    # Then the API returns a safe 400 without attempting ingestion.
    assert response.status_code == 400
    assert response.json()["code"] == "MALFORMED_JSON"
    assert response.json()["errors"] == []
    assert "private document" not in response.text
    ingest.assert_not_awaited()


async def test_non_json_submission_returns_unsupported_media_type(
    api: ApiFixture,
) -> None:
    # Given a batch body with a plain-text media type.
    client, ingest, _ = api

    # When the client submits it.
    response = await client.post(
        PATH,
        content=b"private document",
        headers={**HEADERS, "Content-Type": "text/plain"},
    )

    # Then the API rejects the media type before ingestion.
    assert response.status_code == 415
    assert response.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    ingest.assert_not_awaited()


@pytest.mark.parametrize("key", [None, "sensitive-invalid-key"])
async def test_missing_or_invalid_idempotency_keys_are_rejected_without_echoing_them(
    api: ApiFixture, key: str | None
) -> None:
    # Given a missing or invalid idempotency key.
    client, ingest, _ = api
    headers = {"Idempotency-Key": key} if key else {}

    # When the client submits a valid batch body.
    response = await client.post(PATH, json=VALID_BODY, headers=headers)

    # Then validation identifies the header without revealing its value.
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "Idempotency-Key"
    assert "sensitive-invalid-key" not in response.text
    ingest.assert_not_awaited()


async def test_schema_errors_report_safe_fields_and_claim_indices(
    api: ApiFixture,
) -> None:
    # Given a claim with invalid values and an unknown field.
    client, ingest, _ = api
    claim = {
        **VALID_BODY["claims"][0],
        "provider_code": "unknown private provider",
        "claimed_amount_minor_units": "123",
        "private document": "another sensitive value",
    }

    # When the client submits it.
    response = await client.post(PATH, json={"claims": [claim]}, headers=HEADERS)

    # Then validation reports the safe field names and original claim index.
    assert response.status_code == 422
    error = response.json()
    assert error["code"] == "VALIDATION_ERROR"
    assert {issue["field"] for issue in error["errors"]} == {
        "provider_code",
        "claimed_amount_minor_units",
        "claims",
    }
    assert [issue["claim_index"] for issue in error["errors"]] == [0, 0, 0]
    assert "AXA" in response.text
    for secret in ("unknown private provider", "private document", "another sensitive"):
        assert secret not in response.text
    ingest.assert_not_awaited()


async def test_server_managed_fields_are_reported_with_removal_instructions(
    api: ApiFixture,
) -> None:
    # Given a payload containing fields owned by the server.
    client, ingest, _ = api

    # When the client submits it.
    response = await client.post(
        PATH,
        json={
            "batch_id": "private value",
            "claims": [{**VALID_BODY["claims"][0], "status": "private value"}],
        },
        headers=HEADERS,
    )

    # Then validation identifies the fields and tells the caller to remove them.
    assert response.status_code == 422
    assert response.json()["errors"] == [
        {
            "claim_index": 0,
            "code": "EXTRA_FORBIDDEN",
            "field": "status",
            "message": "Remove status. The server sets this field.",
        },
        {
            "code": "EXTRA_FORBIDDEN",
            "field": "batch_id",
            "message": "Remove batch_id. The server sets this field.",
        },
    ]
    assert "private value" not in response.text
    ingest.assert_not_awaited()


async def test_oversized_content_length_is_rejected_before_body_reads(
    api: ApiFixture,
) -> None:
    # Given a stream that fails if the API reads it.
    client, ingest, _ = api

    async def stream() -> AsyncIterator[bytes]:
        pytest.fail("The server read the body despite the over-limit Content-Length.")
        yield b""

    # When a submission declares an oversized Content-Length.
    response = await client.post(
        PATH,
        headers={
            **HEADERS,
            "Content-Type": "application/json",
            "Content-Length": str(MAX_BATCH_BODY_BYTES + 1),
        },
        content=stream(),
    )

    # Then the API rejects it without reading the stream.
    assert response.status_code == 413
    assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Request-ID"]
    ingest.assert_not_awaited()


@pytest.mark.parametrize("extra_bytes", [0, 1])
@pytest.mark.parametrize("content_length", [None, "1"])
async def test_batch_size_limit_counts_streamed_bytes_not_the_header(
    api: ApiFixture, extra_bytes: int, content_length: str | None
) -> None:
    # Given a stream at or just above the byte limit.
    client, ingest, _ = api

    async def stream() -> AsyncIterator[bytes]:
        yield b'{"claims":[]}'
        yield b" " * (MAX_BATCH_BODY_BYTES - len(b'{"claims":[]}'))
        if extra_bytes:
            yield b"\xff"

    headers = {**HEADERS, "Content-Type": "application/json; charset=utf-8"}
    if content_length is not None:
        headers["Content-Length"] = content_length

    # When a submission streams it with a missing or understated Content-Length.
    response = await client.post(PATH, headers=headers, content=stream())

    # Then validation uses the number of bytes actually received.
    assert response.request.headers.get("Content-Length") == content_length
    # At the limit the JSON reaches schema validation. Over the limit it would
    # fail decoding, so the 413 also proves the byte guard ran before parsing.
    assert response.status_code == (413 if extra_bytes else 422)
    assert response.headers["Cache-Control"] == "no-store"
    if extra_bytes:
        assert response.json()["code"] == "PAYLOAD_TOO_LARGE"
        assert response.json()["errors"] == []
    ingest.assert_not_awaited()


async def test_batch_cors_preflight_allows_local_browser_submissions(
    api: ApiFixture,
) -> None:
    # When a browser preflights a local batch POST.
    response = await api.client.options(
        PATH,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key",
        },
    )

    # Then the API allows the cross-origin request.
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "*"


@pytest.fixture(scope="module")
def batch_operation() -> dict[str, Any]:
    schema = create_app().openapi()
    operation: dict[str, Any] = schema["paths"][PATH]["post"]
    return operation


def test_openapi_requires_idempotency_key(batch_operation: dict[str, Any]) -> None:
    # Given the OpenAPI definition for batch creation.
    parameters = batch_operation["parameters"]

    # When the idempotency header is inspected.
    key = next(param for param in parameters if param["name"] == "Idempotency-Key")

    # Then the header is documented as a required UUID.
    assert key["required"]
    assert key["schema"]["format"] == "uuid"


@pytest.mark.parametrize(
    ("status", "model"),
    [
        ("200", "BatchReceiptResponse"),
        ("201", "BatchReceiptResponse"),
        ("400", "ErrorResponse"),
        ("409", "ErrorResponse"),
        ("413", "ErrorResponse"),
        ("415", "ErrorResponse"),
        ("422", "ErrorResponse"),
        ("500", "ErrorResponse"),
        ("503", "ErrorResponse"),
    ],
)
def test_openapi_documents_the_response_schema_for_each_batch_status(
    batch_operation: dict[str, Any], status: str, model: str
) -> None:
    # Given the OpenAPI definition for batch creation.
    response = batch_operation["responses"][status]

    # When a status response is inspected.
    schema = response["content"]["application/json"]["schema"]

    # Then its body references the expected schema.
    assert schema["$ref"] == f"#/components/schemas/{model}"
