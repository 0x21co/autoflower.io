"""Einstellungen, die zur Laufzeit änderbar sind (WP-118).

**Warum es diese Tabelle geben muss.** Alle Einstellungen der Anlage stehen in der `.env`
und werden beim Start gelesen. Für einen Betreiber mit Serverzugang ist das in Ordnung;
für einen Kunden, der ein gehostetes Produkt bucht, ist es unmöglich — er hat keine
Shell, und ein Neustart ist nichts, was er auslösen soll.

**Warum generisch und nicht `ai_setting`.** Der KI-Anbieter ist nur die erste
Einstellung, die in die Oberfläche gehört; Alarmschwellen, Aufbewahrungsfristen und
Zeitzone werden folgen. Eine Tabelle je Thema hiesse drei Migrationen für dieselbe
Bewegung.

**Was hier NICHT hineingehört:** alles, was den Start betrifft (Datenbankadresse, Ports,
Anmeldepflicht). Wer diese Werte zur Laufzeit ändern könnte, könnte sich selbst
aussperren oder die Anlage von ihren Daten trennen. Welche Schlüssel erlaubt sind, steht
darum als feste Liste im Code (`core/settings_store.py`) und nicht in dieser Tabelle —
eine Tabelle, die ihre eigenen Grenzen definiert, hat keine.

Revision ID: 0033_app_setting
Revises: 0032_camera_controls
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0033_app_setting"
down_revision: str | None = "0032_camera_controls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_setting",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", JSONB(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    op.drop_table("app_setting")
