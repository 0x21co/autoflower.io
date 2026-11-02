"""Kameras (WP-028b, Spec §26).

Eine eigene Tabelle und **kein** `device`: eine Kamera ist eine Quelle, kein Aktor. Als
Gerät hätte sie einen Schaltzustand, einen Platz im Actuation Gateway (ADR-0004) und
Zeilen im Audit Log — alle drei bedeutungslos, und der sicherheitskritischste Pfad des
Projekts trüge einen Sonderfall. Die Begründung steht in `media/camera.py`.

Aufbau wie `device`: sprechende ID, Node, Zone, Treiber und Treiberkonfiguration. Dazu
`interval_minutes` (Spec §26 „Capture every 10 minutes") und `reference_hour` („Daily
reference 12:00", **Ortszeit**).

**`image.camera_id` wird ein Fremdschlüssel.** Vorher war es freier Text, und damit
konnte „Bilder dieser Kamera" auf etwas zeigen, das es nicht gibt. Beim Hochziehen werden
bestehende Werte auf `NULL` gesetzt: es gibt noch keine Kamera, auf die sie zeigen
könnten, und ein Wert, der nirgends hinführt, ist schlechter als keiner. Die Bilder
selbst bleiben — sie sind Historie (§41), und wer sie aufgenommen hat, war ohnehin nur
eine Behauptung.

`ON DELETE SET NULL`: wird eine Kamera abgebaut, bleiben ihre Aufnahmen.

Revision ID: 0007_camera
Revises: 0006_image
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_camera"
down_revision: str | None = "0006_image"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "camera",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("node_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("driver_type", sa.String(length=48), nullable=False),
        sa.Column(
            "driver_config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("interval_minutes", sa.Integer(), nullable=True),
        sa.Column("reference_hour", sa.Integer(), nullable=True),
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
        sa.CheckConstraint(
            "interval_minutes IS NULL OR interval_minutes > 0",
            name="camera_interval_positive",
        ),
        sa.CheckConstraint(
            "reference_hour IS NULL OR (reference_hour >= 0 AND reference_hour <= 23)",
            name="camera_reference_hour_valid",
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["zone_id"], ["zone.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["node_id"], ["node.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_camera_grow", "camera", ["grow_id"])

    # Bestehende Textwerte zeigen auf keine Kamera — siehe Kopf dieser Datei.
    op.execute("UPDATE image SET camera_id = NULL")
    op.alter_column(
        "image",
        "camera_id",
        existing_type=sa.String(length=120),
        type_=sa.String(length=64),
        existing_nullable=True,
    )
    op.create_foreign_key(
        "fk_image_camera", "image", "camera", ["camera_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_image_camera", "image", type_="foreignkey")
    op.alter_column(
        "image",
        "camera_id",
        existing_type=sa.String(length=64),
        type_=sa.String(length=120),
        existing_nullable=True,
    )
    op.drop_index("ix_camera_grow", table_name="camera")
    op.drop_table("camera")
