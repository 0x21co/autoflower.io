"""Saatgutbezogene Wissensbasis (WP-256, Vertrag: docs/SAATGUT_WISSENSBASIS.md, WP-255).

Drei neue Tabellen: `seed_identity` (Saatgutidentität), `seed_knowledge_source`
(Herkunft einer Aussage) und `seed_knowledge_claim` (die Aussage selbst — Grundwissen,
wenn `seed_identity_id` leer ist). Dazu zwei neue Spalten auf `grow`: `seed_identity_id`
(analog zu `profile_id`) und `seed_identity_confirmed_at`.

**Kein Unique-Constraint auf `(breeder, name, variant)`** in `seed_identity` — zwei
Züchter dürfen denselben Sortennamen führen, das ist Mehrdeutigkeit, kein Datenfehler
(Vertrag, Akzeptanz WP-255 #2).

**`seed_knowledge_claim.source_id` ist `NOT NULL`** — jede Aussage braucht eine Quelle,
als Datenbank-Constraint statt Konvention.

Revision ID: 0050_seed_knowledge
Revises: 0049_insight_multivariate_kinds
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0050_seed_knowledge"
down_revision: str | None = "0049_insight_multivariate_kinds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "seed_identity",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("breeder", sa.String(160), nullable=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("variant", sa.String(120), nullable=True),
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("batch", sa.String(80), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index("ix_seed_identity_name", "seed_identity", ["name"])

    op.create_table(
        "seed_knowledge_source",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("publisher", sa.String(200), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("published_at", sa.Date(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "usage_rights",
            sa.Enum(
                "PUBLIC",
                "LICENSED_EXCERPT",
                "SUMMARY_ONLY",
                "INTERNAL_NOTE",
                name="seed_knowledge_source_rights",
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_table(
        "seed_knowledge_claim",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "seed_identity_id",
            sa.String(36),
            sa.ForeignKey("seed_identity.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("property_key", sa.String(80), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scope", sa.String(160), nullable=True),
        sa.Column(
            "evidence_type",
            sa.Enum(
                "MANUFACTURER",
                "SCIENTIFIC",
                "COMMUNITY_OBSERVED",
                "USER_CONFIRMED",
                "UNKNOWN_OR_CONFLICTING",
                name="seed_knowledge_evidence_type",
            ),
            nullable=False,
        ),
        sa.Column(
            "review_status",
            sa.Enum(
                "DRAFT",
                "PENDING_REVIEW",
                "APPROVED",
                "REJECTED",
                "SUPERSEDED",
                name="seed_knowledge_review_status",
            ),
            server_default="DRAFT",
            nullable=False,
        ),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "supersedes_id",
            sa.String(36),
            sa.ForeignKey("seed_knowledge_claim.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_id",
            sa.String(36),
            sa.ForeignKey("seed_knowledge_source.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_knowledge_claim_subject",
        "seed_knowledge_claim",
        ["seed_identity_id", "property_key", "review_status"],
    )

    op.add_column(
        "grow",
        sa.Column(
            "seed_identity_id",
            sa.String(36),
            sa.ForeignKey("seed_identity.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "grow",
        sa.Column("seed_identity_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("grow", "seed_identity_confirmed_at")
    op.drop_column("grow", "seed_identity_id")

    op.drop_index("ix_knowledge_claim_subject", table_name="seed_knowledge_claim")
    op.drop_table("seed_knowledge_claim")
    sa.Enum(name="seed_knowledge_review_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="seed_knowledge_evidence_type").drop(op.get_bind(), checkfirst=True)

    op.drop_table("seed_knowledge_source")
    sa.Enum(name="seed_knowledge_source_rights").drop(op.get_bind(), checkfirst=True)

    op.drop_index("ix_seed_identity_name", table_name="seed_identity")
    op.drop_table("seed_identity")
