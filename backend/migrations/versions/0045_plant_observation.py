"""`plant_observation` — Zeitfenster-Klammer über RGB-, Thermal- und Klimaquelle (WP-245).

Eigene Tabelle statt Zweckentfremdung von `measurement`: eine Beobachtung fasst
Verweise auf Bilder und (künftig, WP-247) Thermal-Aufnahmen zusammen, `measurement.value`
ist für so etwas nicht gedacht. `sources`
enthält nur eingetroffene Quellen; eine fehlende Quelle ist kein gespeicherter Zustand,
sondern wird aus dem Fensterende abgeleitet (`observations/service.py:resolve`).

Revision ID: 0045_plant_observation
Revises: 0044_camera_capture_requested
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045_plant_observation"
down_revision: str | None = "0044_camera_capture_requested"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "plant_observation",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "grow_id",
            sa.String(36),
            sa.ForeignKey("grow.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("zone_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "sources", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"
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
        sa.UniqueConstraint(
            "grow_id", "zone_id", "window_start", name="uq_plant_observation_window"
        ),
    )
    op.create_index(
        "ix_plant_observation_grow_time", "plant_observation", ["grow_id", "window_start"]
    )


def downgrade() -> None:
    op.drop_index("ix_plant_observation_grow_time", table_name="plant_observation")
    op.drop_table("plant_observation")
