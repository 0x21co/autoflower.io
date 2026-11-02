"""`thermal_capture` — rohe MLX90640-Matrixaufnahmen (WP-247).

Eigene Tabelle, kein Zusatzfeld an `plant_observation`: die Rohmatrix ist Nutzdaten, die
Observation hält nur einen Verweis darauf (`sources.canopy_thermal.ref`), genau wie sie
für RGB nur auf `image.id` verweist statt Bildbytes zu tragen (WP-245/246).

Revision ID: 0046_thermal_capture
Revises: 0045_plant_observation
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0046_thermal_capture"
down_revision: str | None = "0045_plant_observation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "thermal_capture",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "grow_id",
            sa.String(36),
            sa.ForeignKey("grow.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("zone_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("variant", sa.String(32), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("cols", sa.Integer(), nullable=False),
        sa.Column("fov_horizontal_deg", sa.Float(), nullable=False),
        sa.Column("fov_vertical_deg", sa.Float(), nullable=False),
        sa.Column("matrix", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("valid_pixel_count", sa.Integer(), nullable=False),
        sa.Column("quality", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("quality_reason", sa.String(32), nullable=True),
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
        sa.CheckConstraint("quality >= 0 AND quality <= 1", name="thermal_quality_in_range"),
    )
    op.create_index("ix_thermal_capture_grow_time", "thermal_capture", ["grow_id", "captured_at"])


def downgrade() -> None:
    op.drop_index("ix_thermal_capture_grow_time", table_name="thermal_capture")
    op.drop_table("thermal_capture")
