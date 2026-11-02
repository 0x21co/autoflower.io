"""Optimization Engine entfernt (WP-108, auf Wunsch des Benutzers).

**Kein Verlust an Wirkung, nur an Verwirrung.** `optimization_profile` griff nur ein,
wenn AI-Modus bereits einen Schaltvorschlag gemacht hatte -- ohne eigene Aktoren hatte die
Engine nie etwas zu tun. Drei Seiten (Ueberwachung, AI-Modus, Optimierung) sahen dabei aus,
als taeten sie dasselbe, und Optimierung war die einzige der drei ohne einen erkennbaren
eigenen Beitrag ohne Hardware.

Geloescht: `backend/ai/optimization.py`, `backend/api/v1/optimization.py`,
`frontend/app/optimization/`, der Router-Eintrag und die Verdrahtung in
`api/context.py` (`action_adapter=OptimizationActionAdapter()` -- der Scheduler nimmt
`action_adapter=None` bereits als vorgesehenen Fall).

`downgrade()` legt die Tabelle wieder an, exakt wie in 0020 -- Zeilen bringt das nicht
zurueck, nur das Schema. Dieselbe ehrliche Grenze wie bei jedem Downgrade dieser Anlage.

Revision ID: 0030_drop_optimization_profile
Revises: 0029_camera_night_window
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_drop_optimization_profile"
down_revision: str | None = "0029_camera_night_window"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_optimization_profile_grow_id", table_name="optimization_profile")
    op.drop_table("optimization_profile")


def downgrade() -> None:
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
        "ix_optimization_profile_grow_id",
        "optimization_profile",
        ["grow_id"],
        unique=True,
    )
