"""Persistente Zielgewichte der Optimization Engine (WP-026, Spec §53).

Revision ID: 0020_optimization_profile
Revises: 0019_digital_twin
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_optimization_profile"
down_revision: str | None = "0019_digital_twin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "optimization_profile",
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("climate_stability", sa.Float(), nullable=False, server_default="50"),
        sa.Column("energy", sa.Float(), nullable=False, server_default="30"),
        sa.Column("noise", sa.Float(), nullable=False, server_default="10"),
        sa.Column("device_wear", sa.Float(), nullable=False, server_default="10"),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "climate_stability >= 0 AND energy >= 0 AND noise >= 0 AND device_wear >= 0",
            name="optimization_weights_non_negative",
        ),
        sa.CheckConstraint(
            "abs(climate_stability + energy + noise + device_wear - 100.0) < 0.001",
            name="optimization_weights_sum_100",
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_optimization_profile_grow_id"),
        "optimization_profile",
        ["grow_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_optimization_profile_grow_id"), table_name="optimization_profile")
    op.drop_table("optimization_profile")
