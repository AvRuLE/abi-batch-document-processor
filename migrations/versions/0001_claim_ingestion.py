"""Create the initial claim ingestion schema."""

import sqlalchemy as sa
from alembic import op

revision = "0001_claim_ingestion"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "batches",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("request_fingerprint", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_batches_idempotency_key"),
        sa.CheckConstraint(
            "octet_length(request_fingerprint) = 32",
            name="ck_batches_fingerprint_length",
        ),
    )
    op.create_table(
        "claims",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("provider_code", sa.Text(), nullable=False),
        sa.Column("external_claim_id", sa.String(128), nullable=False),
        sa.Column("policy_number", sa.String(128), nullable=False),
        sa.Column("claimant_name", sa.String(255), nullable=False),
        sa.Column("claim_type", sa.Text(), nullable=False),
        sa.Column("claimed_amount_minor_units", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="in_progress"),
        sa.Column("document_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["batches.id"], name="fk_claims_batch_id"
        ),
        sa.UniqueConstraint(
            "provider_code", "external_claim_id", name="uq_claims_provider_external"
        ),
        sa.CheckConstraint(
            "claimed_amount_minor_units BETWEEN 1 AND 9007199254740991",
            name="ck_claims_amount_range",
        ),
    )
    op.create_index(
        "ix_batches_created_at_id",
        "batches",
        [sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_claims_batch_id", "claims", ["batch_id"])
    op.create_index("ix_claims_external_claim_id", "claims", ["external_claim_id"])
    op.create_index("ix_claims_policy_number", "claims", ["policy_number"])


def downgrade() -> None:
    op.drop_table("claims")
    op.drop_table("batches")
