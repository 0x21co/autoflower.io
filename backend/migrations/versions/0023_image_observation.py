"""Bildauswertung: Beobachtungen zu einem Bild (WP-059a, ADR-0019, Spec §27, §77).

Eine eigene Tabelle und keine Spalte an `image`: zu einem Bild kann es mehrere Aussagen
geben — von zwei Modellen, oder von demselben Modell zu zwei Zeitpunkten. Genau dieser
Vergleich ist der Zweck (ADR-0019 §3).

Revision ID: 0023_image_observation
Revises: 0022_firmware_release_signature
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_image_observation"
down_revision: str | None = "0022_firmware_release_signature"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "image_observation",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("image_id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=48), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["image_id"], ["image.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_image_observation_grow_time", "image_observation", ["grow_id", "observed_at"]
    )
    op.create_index("ix_image_observation_image", "image_observation", ["image_id"])


def downgrade() -> None:
    op.drop_index("ix_image_observation_image", table_name="image_observation")
    op.drop_index("ix_image_observation_grow_time", table_name="image_observation")
    op.drop_table("image_observation")
