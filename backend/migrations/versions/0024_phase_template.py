"""Phasen-Template-Bibliothek (WP-082, ADR-0020, Spec §12).

Eine eigene Tabelle und kein `ProfileKind.PHASES`: ein Grow-Profil ist ein Rezept für
eine **Anlage** und bringt Zonen und Sicherheitsgrenzen mit, ein Phasen-Template ist
enger und wird beim Anlegen eines Grows ausgewaehlt. Die Begruendung steht in ADR-0020.

Dazu zwei Spalten an `grow_phase`:

* `ramps` — Verlauf der Zielwerte innerhalb einer Phase. In der spaeten Bluete werden
  Temperatur und Feuchte ueber die Wochen abgesenkt; ohne Rampe waere der Uebergang ein
  Sprung beim Phasenwechsel.
* `template_key` — reine Herkunftsangabe, **bewusst kein Fremdschluessel**: die Phasen
  eines Grows sind Kopien, damit ein laufender Grow sich nicht aendert, weil jemand ein
  Template bearbeitet.

Revision ID: 0024_phase_template
Revises: 0023_image_observation
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_phase_template"
down_revision: str | None = "0023_image_observation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "phase_template",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("medium", sa.String(length=32), nullable=True),
        sa.Column("cultivar_type", sa.String(length=32), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(length=200), nullable=True),
        sa.Column(
            "data", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"
        ),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", "version", name="uq_phase_template_key_version"),
    )
    op.create_index(op.f("ix_phase_template_key"), "phase_template", ["key"])

    op.add_column(
        "grow_phase",
        sa.Column(
            "ramps", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"
        ),
    )
    op.add_column("grow_phase", sa.Column("template_key", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("grow_phase", "template_key")
    op.drop_column("grow_phase", "ramps")
    op.drop_index(op.f("ix_phase_template_key"), table_name="phase_template")
    op.drop_table("phase_template")
