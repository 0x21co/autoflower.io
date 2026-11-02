"""Sicherheitsgrenzen am Grow (WP-012).

Spec §35 verlangt konfigurierbare Grenzen: Höchst- und Tiefsttemperatur,
Höchstfeuchte, maximaler Geräteausgang, maximale Pumpenlaufzeit, Mindestzeit
zwischen Schaltvorgängen, maximale Wassermenge je Vorgang und je Tag,
Sensor-Stale-Timeout.

Als JSON-Spalte am Grow, aus demselben Grund wie `grow_phase.targets`: die Menge der
Grenzen ist offen, und sie sollen sich mit einem Profil exportieren lassen (§13).
Struktur und Bedeutung stehen in `automation.safety.SafetyLimits`.

Revision ID: 0003_safety_limits
Revises: 0002_continuous_aggregates
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_safety_limits"
down_revision: str | None = "0002_continuous_aggregates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "grow",
        sa.Column(
            "safety_limits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("grow", "safety_limits")
