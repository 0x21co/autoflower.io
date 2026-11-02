"""Passwortwechsel erzwingen können (WP-124).

`scripts/install.sh` legt beim Einrichten einen Owner mit einem zufälligen Passwort an und
schreibt es ins Installationsprotokoll. Das ist der einzige Weg, der ohne festes Passwort
im Repository auskommt (§58) und ohne den Wettlauf, den die offene Erstanlage auf einem
öffentlich erreichbaren Server bedeutet: dort wird der Owner, wer zuerst da ist.

Der Preis ist ein Passwort, das im Klartext in einer Datei steht. Diese Spalte ist die
Gegenleistung — sie macht daraus einen **Einmalschlüssel**: solange sie gesetzt ist,
beantwortet die Anlage nichts ausser dem Passwortwechsel.

**Vorgabe `false`, nicht `true`.** Bestehende Benutzer haben ihr Passwort selbst gewählt;
sie beim nächsten Start auszusperren wäre eine Migration, die Schaden anrichtet.

Revision ID: 0035_must_change_password
Revises: 0034_drop_forecast_metric
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035_must_change_password"
down_revision: str | None = "0034_drop_forecast_metric"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_user",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("app_user", "must_change_password")
