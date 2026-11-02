"""Befristete Reservierung eines Geräteausgangs (WP-374a/c).

Siehe `automation/models.py::OutputHold` für die Begründung.

Revision ID: 0067_output_hold
Revises: 0066_coach_metrics
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0067_output_hold"
down_revision: str | None = "0066_coach_metrics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "output_hold",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("restore_output", sa.Float(), nullable=False),
        sa.Column("actor", sa.String(length=20), nullable=False),
        sa.Column("actor_id", sa.String(length=120), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["device_id"], ["device.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id"),
    )
    op.create_index("ix_output_hold_grow_id", "output_hold", ["grow_id"])
    op.create_index("ix_output_hold_until", "output_hold", ["until"])


def downgrade() -> None:
    op.drop_index("ix_output_hold_until", table_name="output_hold")
    op.drop_index("ix_output_hold_grow_id", table_name="output_hold")
    op.drop_table("output_hold")
