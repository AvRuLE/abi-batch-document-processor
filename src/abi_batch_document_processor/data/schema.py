"""SQLAlchemy Core metadata for persisted claim ingestion."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)

metadata = MetaData()

batches = Table(
    "batches",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("idempotency_key", Uuid, nullable=False),
    Column("request_fingerprint", LargeBinary, nullable=False),
    Column(
        "created_at", DateTime(timezone=True), nullable=False, server_default=func.now()
    ),
    UniqueConstraint("idempotency_key", name="uq_batches_idempotency_key"),
    CheckConstraint(
        "octet_length(request_fingerprint) = 32", name="ck_batches_fingerprint_length"
    ),
)

claims = Table(
    "claims",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column(
        "batch_id",
        Uuid,
        ForeignKey("batches.id", name="fk_claims_batch_id"),
        nullable=False,
    ),
    Column("provider_code", Text, nullable=False),
    Column("external_claim_id", String(128), nullable=False),
    Column("policy_number", String(128), nullable=False),
    Column("claimant_name", String(255), nullable=False),
    Column("claim_type", Text, nullable=False),
    Column("claimed_amount_minor_units", BigInteger, nullable=False),
    Column("currency", Text, nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("status", Text, nullable=False, server_default="in_progress"),
    Column("document_text", Text, nullable=False),
    Column(
        "created_at", DateTime(timezone=True), nullable=False, server_default=func.now()
    ),
    UniqueConstraint(
        "provider_code", "external_claim_id", name="uq_claims_provider_external"
    ),
    CheckConstraint(
        "claimed_amount_minor_units BETWEEN 1 AND 9007199254740991",
        name="ck_claims_amount_range",
    ),
)

Index("ix_batches_created_at_id", batches.c.created_at.desc(), batches.c.id.desc())
Index("ix_claims_batch_id", claims.c.batch_id)
Index("ix_claims_external_claim_id", claims.c.external_claim_id)
Index("ix_claims_policy_number", claims.c.policy_number)
