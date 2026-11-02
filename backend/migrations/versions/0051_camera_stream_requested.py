"""Live-Ansicht angefordert (WP-261, ADR-0030).

Additiv, wie `0044_camera_capture_requested`: ein Zeitstempel, bis wann jemand die
Live-Ansicht dieser Kamera sehen will. `NULL` heisst: niemand sieht gerade zu.

**Als `0051` statt `0050` angelegt** — `0050_seed_knowledge` (WP-256, Saatgut-
Wissensbasis) hatte auf `main` dieselbe Nummer bereits belegt, als dieser Zweig
zusammengefuehrt wurde. Reine Umnummerierung, keine andere Aenderung.

Revision ID: 0051_camera_stream_requested
Revises: 0050_seed_knowledge
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0051_camera_stream_requested"
down_revision: str | None = "0050_seed_knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "camera",
        sa.Column("stream_requested_until", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("camera", "stream_requested_until")
