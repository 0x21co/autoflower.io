"""Zustand stetiger Regler an der Automation (WP-011b).

Spec §20 verlangt einen PID-Regler. Dessen Integrator, letzter Messwert und die seit
der letzten Neuberechnung verstrichene Zeit müssen einen Neustart überleben: sonst
fängt der Regler jedes Mal bei null an und der Ausgang springt — genau das, was ein
Integralanteil verhindern soll.

Als JSON-Spalte, aus demselben Grund wie `automation.action`: ein zweiter Reglertyp
(etwa ein Rampengenerator für WP-011c) soll keine Migration brauchen. Struktur und
Bedeutung stehen in `automation.pid.PidState`.

Revision ID: 0004_controller_state
Revises: 0003_safety_limits
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_controller_state"
down_revision: str | None = "0003_safety_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "automation",
        sa.Column(
            "controller_state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("automation", "controller_state")
