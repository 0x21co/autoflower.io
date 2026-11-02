"""Bildablage (WP-028a, ADR-0009).

Die Tabelle hält die Metadaten; die Bilddatei selbst liegt im Volume unter
`MOTHERPLANT_MEDIA_ROOT`. **Diese Zeile ist die Wahrheit darüber, welche Bilder es gibt** —
die Begründung, warum keine Blobs, steht in ADR-0009 (kurz: 4-9 GB je Grow machen aus
`pg_dump` eine Sicherung, die niemand mehr macht, und ffmpeg liest Bildfolgen als
Dateien).

`path` ist relativ und `unique`: zwei Zeilen dürfen nie auf dieselbe Datei zeigen, sonst
wäre nach dem Löschen der einen die andere ein Verweis ins Leere.

Die Enum-Werte stehen als **Namen** in der Datenbank (`MANUAL`, `JPEG`), nicht als
Werte — so macht es SQLAlchemy ohne `values_callable`, und so halten es alle anderen
Tabellen dieses Schemas seit 0001. Nach draussen geht über Pydantic der Wert
(`manual`, `jpeg`). Eine Tabelle, die es anders macht, wäre eine Ausnahme, die niemand
erwartet.

`event_id` ist `SET NULL` und nicht `CASCADE` — verschwindet die Notiz, bleibt das Foto.
`grow_id` ist `CASCADE`, aber die Prüfung aus WP-043 zählt Bilder mit, damit „Grow
löschen" nicht still Gigabyte an Aufnahmen mitnimmt.

Revision ID: 0006_image
Revises: 0005_audit_repeat_count
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_image"
down_revision: str | None = "0005_audit_repeat_count"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "image",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("camera_id", sa.String(length=120), nullable=True),
        sa.Column("event_id", sa.String(length=36), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("MANUAL", "INTERVAL", "REFERENCE", name="image_kind"),
            nullable=False,
        ),
        sa.Column(
            "image_format",
            sa.Enum("JPEG", "PNG", "WEBP", name="image_format"),
            nullable=False,
        ),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=300), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["event_id"], ["grow_event.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("path"),
    )
    op.create_index("ix_image_grow_time", "image", ["grow_id", "captured_at"])
    op.create_index("ix_image_kind_time", "image", ["kind", "captured_at"])


def downgrade() -> None:
    op.drop_index("ix_image_kind_time", table_name="image")
    op.drop_index("ix_image_grow_time", table_name="image")
    op.drop_table("image")
    sa.Enum(name="image_format").drop(op.get_bind())
    sa.Enum(name="image_kind").drop(op.get_bind())
