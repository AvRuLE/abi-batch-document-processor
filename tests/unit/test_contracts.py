import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from abi_batch_document_processor.api.models.ingestion import (
    BatchReceiptResponse,
    BatchRequest,
)
from abi_batch_document_processor.domain import (
    MAX_AMOUNT_MINOR_UNITS,
    MAX_CLAIMS_PER_BATCH,
    MAX_DOCUMENT_LENGTH,
    MAX_IDENTIFIER_LENGTH,
    ProviderCode,
)
from abi_batch_document_processor.services.exceptions import BatchValidationError
from abi_batch_document_processor.services.fingerprint import fingerprint_batch
from abi_batch_document_processor.services.models.ingestion import BatchReceipt
from abi_batch_document_processor.services.validation import validate_batch

NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)


def claim(**fields: object) -> dict[str, object]:
    return {
        "provider_code": "AXA",
        "external_claim_id": "000A-1",
        "policy_number": "000A-2",
        "claimant_name": "A. García",
        "claim_type": "MOTOR",
        "claimed_amount_minor_units": 100,
        "currency": "EUR",
        "received_at": "2026-12-23T12:00:00Z",
        "document_text": "Document text",
        **fields,
    }


def test_normalization_preserves_identifiers_and_document_formatting() -> None:
    document = "  Notes\n\tAdditional line\r\n"
    request = BatchRequest.model_validate(
        {
            "claims": [
                claim(
                    provider_code="  axa ",
                    external_claim_id="  000a-1  ",
                    policy_number="  000A-2  ",
                    claimant_name="  王  García  ",
                    received_at="2026-12-23T12:00:00+00:00",
                    document_text=document,
                )
            ]
        }
    )
    (normalized,) = request.to_input().claims
    assert normalized.provider_code is ProviderCode.AXA
    assert normalized.external_claim_id == "000a-1"
    assert normalized.policy_number == "000A-2"
    assert normalized.claimant_name == "王  García"
    assert normalized.received_at == NOW
    assert normalized.received_at.tzinfo is UTC
    assert normalized.document_text == document


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("provider_code", "other", "enum"),
        ("external_claim_id", "  ", "string_too_short"),
        ("external_claim_id", "🚗" * (MAX_IDENTIFIER_LENGTH + 1), "string_too_long"),
        ("policy_number", "\n000A-2 ", "invalid_characters"),
        ("policy_number", 100, "string_type"),
        ("claimant_name", "Private\u0085Name", "invalid_characters"),
        ("claimant_name", "🚗" * 256, "string_too_long"),
        ("claim_type", "motor", "enum"),
        ("currency", "CAD", "enum"),
        ("currency", "eur", "enum"),
        ("claimed_amount_minor_units", True, "int_type"),
        ("claimed_amount_minor_units", "100", "int_type"),
        ("claimed_amount_minor_units", 100.0, "int_type"),
        ("claimed_amount_minor_units", 0, "greater_than_equal"),
        ("claimed_amount_minor_units", MAX_AMOUNT_MINOR_UNITS + 1, "less_than_equal"),
        ("received_at", 1_798_027_200, "invalid_utc_datetime"),
        ("received_at", "2026-12-23T12:00:00", "invalid_utc_datetime"),
        ("received_at", "2026-12-23T12:00:00+01:00", "invalid_utc_datetime"),
        ("received_at", "2026-12-23T12:00:00-00:00", "invalid_utc_datetime"),
        ("received_at", "2026-12-23T12:00:00.1234567Z", "invalid_utc_datetime"),
        ("document_text", "  \n\t", "blank_string"),
        ("document_text", "Private\x00text", "invalid_characters"),
        ("document_text", "🚗" * (MAX_DOCUMENT_LENGTH + 1), "string_too_long"),
        ("status", "in_progress", "extra_forbidden"),
    ],
)
def test_rejects_malformed_claim_fields(field: str, value: object, code: str) -> None:
    with pytest.raises(ValidationError) as raised:
        BatchRequest.model_validate({"claims": [claim(**{field: value})]})
    (error,) = raised.value.errors()
    assert error["loc"] == ("claims", 0, field)
    assert error["type"] == code


def test_rejects_extra_batch_fields_and_reports_all_schema_issues() -> None:
    with pytest.raises(ValidationError) as raised:
        BatchRequest.model_validate(
            {
                "claims": [
                    claim(claim_type="vehicle", status="in_progress"),
                    claim(policy_number=" "),
                ],
                "batch_id": str(uuid4()),
            }
        )
    assert [error["loc"] for error in raised.value.errors()] == [
        ("claims", 0, "claim_type"),
        ("claims", 0, "status"),
        ("claims", 1, "policy_number"),
        ("batch_id",),
    ]


@pytest.mark.parametrize("count", [0, MAX_CLAIMS_PER_BATCH + 1])
def test_rejects_batch_counts_outside_claim_limit(count: int) -> None:
    with pytest.raises(ValidationError):
        BatchRequest.model_validate({"claims": [claim()] * count})


def test_json_schema_publishes_required_bounds_and_provider_codes() -> None:
    schema = BatchRequest.model_json_schema()
    claims_schema = schema["properties"]["claims"]
    claim_fields = schema["$defs"]["ClaimRequest"]["properties"]
    amount = claim_fields["claimed_amount_minor_units"]
    assert claims_schema["minItems"] == 1
    assert claims_schema["maxItems"] == MAX_CLAIMS_PER_BATCH
    assert amount["type"] == "integer"
    assert amount["maximum"] == MAX_AMOUNT_MINOR_UNITS
    assert claim_fields["document_text"]["maxLength"] == MAX_DOCUMENT_LENGTH
    assert claim_fields["received_at"]["format"] == "date-time"
    assert schema["$defs"]["ProviderCode"]["enum"] == list(ProviderCode)


def test_accepts_inclusive_limits_in_unicode_code_points() -> None:
    request = BatchRequest.model_validate(
        {
            "claims": [
                claim(
                    external_claim_id="  " + "🚗" * MAX_IDENTIFIER_LENGTH,
                    claimant_name="🚗" * 255,
                    claimed_amount_minor_units=MAX_AMOUNT_MINOR_UNITS,
                    document_text="🚗" * MAX_DOCUMENT_LENGTH,
                ),
                *(
                    claim(external_claim_id=str(index), claimed_amount_minor_units=1)
                    for index in range(MAX_CLAIMS_PER_BATCH - 1)
                ),
            ]
        }
    )
    batch = request.to_input()
    validate_batch(batch, now=NOW)
    assert len(batch.claims) == MAX_CLAIMS_PER_BATCH
    assert len(batch.claims[0].external_claim_id) == MAX_IDENTIFIER_LENGTH
    assert len(batch.claims[0].document_text) == MAX_DOCUMENT_LENGTH


def test_reports_business_issues_at_original_claim_indices() -> None:
    latest_receipt = NOW + timedelta(minutes=5)
    just_after_cutoff = latest_receipt + timedelta(microseconds=1)
    batch = BatchRequest.model_validate(
        {
            "claims": [
                claim(provider_code=" axa", external_claim_id=" 01 "),
                claim(
                    provider_code="AIG",
                    external_claim_id="01",
                    received_at=latest_receipt.isoformat(),
                ),
                claim(
                    external_claim_id="01",
                    received_at=just_after_cutoff.isoformat(),
                ),
            ]
        }
    ).to_input()
    with pytest.raises(BatchValidationError) as raised:
        validate_batch(batch, now=NOW)
    assert [
        (issue.code, issue.claim_index, issue.field) for issue in raised.value.issues
    ] == [
        ("DUPLICATE_CLAIM_IN_BATCH", 0, "external_claim_id"),
        ("DUPLICATE_CLAIM_IN_BATCH", 2, "external_claim_id"),
        ("RECEIVED_AT_IN_FUTURE", 2, "received_at"),
    ]


def test_fingerprint_ignores_order_format_and_normalized_differences() -> None:
    first = claim(provider_code="AXA", external_claim_id="01")
    second = claim(provider_code="AIG", external_claim_id="01", document_text="🌍\n")
    equivalent_first = {
        **first,
        "provider_code": " axa ",
        "external_claim_id": " 01 ",
        "claimant_name": " A. García ",
        "received_at": "2026-12-23T12:00:00.0000000+00:00",
    }
    original = BatchRequest.model_validate({"claims": [first, second]}).to_input()
    imported = BatchRequest.model_validate_json(
        json.dumps({"claims": [second, equivalent_first]}, indent=4, sort_keys=True)
    ).to_input()

    assert original.claims[0].provider_code is ProviderCode.AXA
    assert imported.claims[0].provider_code is ProviderCode.AIG
    assert fingerprint_batch(original) == fingerprint_batch(imported)
    assert len(fingerprint_batch(original)) == 32


@pytest.mark.parametrize(
    "changes",
    [
        {"document_text": "Document text "},
        {"external_claim_id": "000a-1"},
        {"policy_number": "000a-2"},
        {"provider_code": "AIG"},
        {"claimant_name": "a. García"},
        {"claim_type": "OTHER"},
        {"claimed_amount_minor_units": 101},
        {"currency": "KWD"},
        {"received_at": "2026-12-23T12:00:00.000001Z"},
    ],
)
def test_fingerprint_changes_with_claim_content(changes: dict[str, object]) -> None:
    original = BatchRequest.model_validate({"claims": [claim()]}).to_input()
    changed = BatchRequest.model_validate({"claims": [claim(**changes)]}).to_input()
    assert fingerprint_batch(original) != fingerprint_batch(changed)


def test_receipt_serializes_as_utc_without_claim_data() -> None:
    batch_id = uuid4()
    receipt = BatchReceipt(
        batch_id=batch_id, claim_count=1, submitted_at=NOW, replayed=False
    )
    assert BatchReceiptResponse.model_validate(receipt).model_dump(mode="json") == {
        "batch_id": str(batch_id),
        "claim_count": 1,
        "submitted_at": "2026-12-23T12:00:00Z",
        "replayed": False,
    }
