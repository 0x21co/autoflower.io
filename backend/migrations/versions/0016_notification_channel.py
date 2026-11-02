"""Zustellkanäle für Alerts (WP-033b, Spec §38, §60).

**Eine eigene Tabelle und nicht die Sicherheitsgrenzen.** Die Begründung steht im Workplan;
kurz: `PUT /safety` ersetzt vollständig, also hänge ein Kanal sonst an einem Aufruf, der
Temperaturgrenzen setzt. Ausserdem verlangt das Ändern von Grenzen die Rolle `admin`
(WP-031b) — richtig für Grenzen, falsch für eine Telegram-Adresse.

`last_error` und `last_success_at` sind der eigentliche Grund für Spalten statt JSON: **ein
fehlgeschlagener Versand, den niemand sieht, sieht aus wie „kein Alarm"** (§38), und das ist
der gefährlichste Zustand von allen. Er gehört an eine Stelle, die man abfragen kann.

`grow_id` ist **nullable**: ein Kanal ohne Grow gilt für alle. Eine Anlage mit drei Zelten hat
meist einen Weg nach draussen, nicht drei.

Revision ID: 0016_notification_channel
Revises: 0015_users_and_sessions
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_notification_channel"
down_revision: str | None = "0015_users_and_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notification_channel",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("channel_type", sa.String(length=64), nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("min_severity", sa.String(length=16), server_default="warning", nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_channel_grow", "notification_channel", ["grow_id", "enabled"])


def downgrade() -> None:
    op.drop_index("ix_notification_channel_grow", table_name="notification_channel")
    op.drop_table("notification_channel")
