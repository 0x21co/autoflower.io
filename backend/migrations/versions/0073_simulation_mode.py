"""Simulationsmodus: `simulated_action` und die beiden Schalter am Grow (WP-474b).

Die Begruendung, warum das eine **eigene Tabelle** ist und kein `AuditEntry` mit einem
neuen `ActorType`, steht bei `automation/models.py::SimulatedAction`. Kurz: die Leser des
Audit Logs (Digital Twin, Wirkungsmessung, Grow-Report, Alert-Zaehler) rechnen dort mit
tatsaechlichen Vorgaengen; eine Hypothese dazwischen muesste jeder einzelne von ihnen
ausschliessen — auch jeder kuenftige.

Kein Enum wird erweitert, keine bestehende Spalte angefasst: rein additiv.

Revision ID: 0073_simulation_mode
Revises: 0072_output_hold_quantity
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0073_simulation_mode"
down_revision: str | None = "0072_output_hold_quantity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulated_action",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("device_name", sa.String(length=120), nullable=False),
        sa.Column("from_output", sa.Float(), nullable=False),
        sa.Column("output", sa.Float(), nullable=False),
        sa.Column("power", sa.Boolean(), nullable=False),
        sa.Column("automation_name", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["grow_id"],
            ["grow.id"],
            name=op.f("fk_simulated_action_grow_id_grow"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulated_action")),
    )
    op.create_index(
        "ix_simulated_action_grow_time",
        "simulated_action",
        ["grow_id", "occurred_at"],
        unique=False,
    )

    op.add_column(
        "grow",
        sa.Column("simulation_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("grow", sa.Column("simulation_ran_until", sa.DateTime(timezone=True)))
    # `server_default` nur fuer die bestehenden Zeilen; neue Zeilen bekommen ihren Wert
    # aus dem Modell (dasselbe Muster wie bei frueheren Bool-Spalten dieses Projekts).
    op.alter_column("grow", "simulation_enabled", server_default=None)

    # Die Timeline kennt genau **eine** Quellenliste (`grow/models.py::EventSource`), auch
    # wenn die simulierten Zeilen aus einer anderen Tabelle stammen — sonst muesste jede
    # Anzeige und jeder Filter zwei Aufzaehlungen kennen. Additiv wie 0057/0049; SQLAlchemy
    # schreibt bei `Enum(PythonEnum)` den **Namen**, darum Grossbuchstaben.
    op.execute("ALTER TYPE event_source ADD VALUE IF NOT EXISTS 'SIMULATION'")


def downgrade() -> None:
    # `event_source` behaelt seinen neuen Wert: PostgreSQL kennt kein
    # `ALTER TYPE ... DROP VALUE`, und ein zusaetzlicher, unbenutzter Enum-Wert schadet
    # nicht (dieselbe Grenze wie bei 0049/0057 — dort bricht das Downgrade deshalb ab,
    # hier nicht, weil die uebrigen Schritte fuer sich vollstaendig zuruecknehmbar sind).
    op.drop_column("grow", "simulation_ran_until")
    op.drop_column("grow", "simulation_enabled")
    op.drop_index("ix_simulated_action_grow_time", table_name="simulated_action")
    op.drop_table("simulated_action")
