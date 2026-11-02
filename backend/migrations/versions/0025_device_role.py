"""Rolle eines Geraets im Regelkreis (WP-083, Spec §12).

Der Unterschied zu `device.type`: `type` ist freier Text und sagt, *was das Geraet ist*;
`role` sagt, *was es im Regelkreis tut*, und daraus leitet die Regelsynthese (WP-084) die
Wirkrichtung ab. Deshalb ist `role` ein **Enum** und `type` bleibt Text — bei freiem Text
staenden „Abluft", „abluft" und `exhaust-main` als drei Rollen nebeneinander, und die
Anlage muesste raten, welche davon kuehlt.

Die Liste wird **vollstaendig** angelegt, auch `pump` und `co2`, die der erste Wurf des
AI-Modus nicht regelt: eine geschlossene Enum spaeter zu erweitern kostet eine weitere
Migration.

Revision ID: 0025_device_role
Revises: 0024_phase_template
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_device_role"
down_revision: str | None = "0024_phase_template"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = (
    "EXHAUST",
    "INTAKE",
    "CIRCULATION",
    "HEATER",
    "COOLER",
    "HUMIDIFIER",
    "DEHUMIDIFIER",
    "LIGHT",
    "PUMP",
    "CO2",
)
"""**Die Namen, nicht die Werte** — Projektkonvention seit `0001_initial_schema`.

SQLAlchemy schreibt bei `Enum(PythonEnum)` vorgegeben den *Namen* in die Datenbank
(`ON_OFF`, nicht `on_off`); `control_mode` und `grow_status` stehen dort genauso. Eine
Migration mit den Werten legt einen Typ an, in den nichts hineinpasst — und der Fehler
kommt erst beim ersten INSERT.
"""


def upgrade() -> None:
    role = sa.Enum(*ROLES, name="device_role")
    role.create(op.get_bind(), checkfirst=True)
    op.add_column("device", sa.Column("role", role, nullable=True))
    op.create_index(op.f("ix_device_role"), "device", ["role"])


def downgrade() -> None:
    op.drop_index(op.f("ix_device_role"), table_name="device")
    op.drop_column("device", "role")
    sa.Enum(name="device_role").drop(op.get_bind(), checkfirst=True)
