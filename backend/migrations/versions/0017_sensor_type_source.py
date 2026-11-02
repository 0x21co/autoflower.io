"""Herkunft eines Sensor-Typs (WP-033c, Spec §7, §60).

§7 verlangt, dass **neue Sensor-Typen über Plugins** dazukommen können. Typen sind seit
WP-003 Daten und kein Enum — es fehlte also nur der Weg, auf dem ein Plugin Zeilen mitbringt.

`source` sagt, **woher** eine Zeile kommt: `builtin` für die kanonischen Typen aus dem Seed,
sonst der Schlüssel des Plugins. Ohne diese Spalte lässt sich nicht unterscheiden, was der
Kern kennt und was jemand mitgebracht hat — und dann weiss auch niemand, was beim Entfernen
eines Plugins zurückbleibt.

**Vorhandene Zeilen werden `builtin`.** Sie stammen aus dem Seed; alles andere wäre eine
Behauptung über eine Herkunft, die niemand mehr feststellen kann.

Revision ID: 0017_sensor_type_source
Revises: 0016_notification_channel
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_sensor_type_source"
down_revision: str | None = "0016_notification_channel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sensor_type",
        sa.Column("source", sa.String(length=64), server_default="builtin", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("sensor_type", "source")
