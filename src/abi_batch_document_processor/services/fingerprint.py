import json
from dataclasses import asdict
from datetime import UTC
from hashlib import sha256

from abi_batch_document_processor.services.models.ingestion import BatchInput


def fingerprint_batch(batch: BatchInput) -> bytes:
    """Hash normalized claims in identity order for idempotent replay."""
    claims: list[dict[str, object]] = []
    for claim in sorted(batch.claims, key=lambda claim: claim.key):
        fields: dict[str, object] = asdict(claim)
        fields["received_at"] = claim.received_at.astimezone(UTC).isoformat()
        claims.append(fields)

    canonical: str = json.dumps(
        {"claims": claims},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return sha256(canonical.encode("utf-8")).digest()
