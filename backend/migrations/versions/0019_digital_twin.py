"""Grow-spezifisches Wirkungsmodell (WP-025, Spec §50–§52, §54).

Eine Zeile je Grow, Gerät und Messgröße. Sie ist Modell und strukturierte AI Memory zugleich:
Erwartungswert ohne Stichprobenzahl, Streuung und Zeitraum wäre eine Zahl ohne Beleg.

``device_id`` ist absichtlich kein Fremdschlüssel. Die Wirkung ist Grow-Historie und soll
ein ausdrücklich gelöschtes Gerät überleben; ``grow_id`` löscht sie mit dem ganzen Grow.

Revision ID: 0019_digital_twin
Revises: 0018_drop_sensor_type_source
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_digital_twin"
down_revision: str | None = "0018_drop_sensor_type_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "digital_twin_effect",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=120), nullable=False),
        sa.Column("quantity", sa.String(length=64), nullable=False),
        sa.Column("effect_per_output", sa.Float(), nullable=False),
        sa.Column("dispersion", sa.Float(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("window_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "method",
            sa.String(length=32),
            server_default="median_effect_v1",
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "grow_id",
            "device_id",
            "quantity",
            name="uq_digital_twin_effect_subject",
        ),
    )
    op.create_index(
        "ix_digital_twin_effect_grow_id", "digital_twin_effect", ["grow_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_digital_twin_effect_grow_id", table_name="digital_twin_effect")
    op.drop_table("digital_twin_effect")
