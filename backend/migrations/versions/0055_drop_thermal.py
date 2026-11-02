"""Rückbau des Thermal-Features (WP-247/248/249/250/252/253/273).

Auf Benutzerentscheidung vollständig entfernt: die Kopplung zwischen RGB-Pflanzenmaske
und Thermal-Matrix (WP-250/273) blieb ohne echte optische Kalibrierung eine grobe
Näherung über deklarierte Sichtfeld-Winkel, keine gemessene Registrierung — ohne reale
Kalibrierhardware (WP-248, nie gebaut) blieb der Mehrwert zu unsicher, um die laufende
Komplexität (eigener Sensor-Typ, eigene Tabellen, eigener Ingest-Pfad) zu rechtfertigen.

Entfernt: die Tabellen `thermal_capture` (0046) und `thermal_sensor` (0048) sowie die
vier abgeleiteten Kennzahlen (`canopy_temp_p50`, `canopy_temp_p90`, `thermal_spread`,
`hotspot_area`) aus `derived_metric` — `derived_metric.metric` ist eine einfache
Textspalte ohne DB-Enum (`sensors/models.py`), das Löschen der Zeilen reicht.

**Kein Downgrade.** Eine echte Umkehrung würde die gelöschten Messdaten erfinden
müssen — das widerspräche CLAUDE.md §2 genauso wie jede andere erfundene Genauigkeit.
`downgrade()` stellt nur das Schema wieder her (leere Tabellen), nicht die Messwerte.

Revision ID: 0055_drop_thermal
Revises: 0054_insight_feedback
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0055_drop_thermal"
down_revision: str | None = "0054_insight_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

THERMAL_METRICS = ("canopy_temp_p50", "canopy_temp_p90", "thermal_spread", "hotspot_area")


def upgrade() -> None:
    op.execute(
        sa.text("DELETE FROM derived_metric WHERE metric = ANY(:metrics)").bindparams(
            sa.bindparam("metrics", value=list(THERMAL_METRICS), type_=postgresql.ARRAY(sa.Text()))
        )
    )
    # `thermal_capture` zuerst: seine Fremdschlüssel auf `thermal_sensor` verschwinden mit
    # der ganzen Tabelle, eine einzelne `drop_constraint` davor ist nicht nötig.
    op.drop_index("ix_thermal_capture_grow_time", table_name="thermal_capture")
    op.drop_table("thermal_capture")
    op.drop_index("ix_thermal_sensor_grow", table_name="thermal_sensor")
    op.drop_table("thermal_sensor")


def downgrade() -> None:
    # Stellt nur das Schema wieder her — die gelöschten Messdaten (Rohmatrizen,
    # Kennzahlen) sind unwiederbringlich weg, siehe Modul-Docstring.
    op.create_table(
        "thermal_sensor",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("node_id", sa.String(length=64), nullable=True),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("variant", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["node_id"], ["node.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["zone_id"], ["zone.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("node_id", name="uq_thermal_sensor_node"),
    )
    op.create_index("ix_thermal_sensor_grow", "thermal_sensor", ["grow_id"])

    op.create_table(
        "thermal_capture",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "grow_id", sa.String(36), sa.ForeignKey("grow.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("zone_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("variant", sa.String(32), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("cols", sa.Integer(), nullable=False),
        sa.Column("fov_horizontal_deg", sa.Float(), nullable=False),
        sa.Column("fov_vertical_deg", sa.Float(), nullable=False),
        sa.Column("matrix", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("valid_pixel_count", sa.Integer(), nullable=False),
        sa.Column("quality", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("quality_reason", sa.String(32), nullable=True),
        sa.Column("thermal_sensor_id", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quality >= 0 AND quality <= 1", name="thermal_quality_in_range"),
        sa.ForeignKeyConstraint(
            ["thermal_sensor_id"],
            ["thermal_sensor.id"],
            ondelete="SET NULL",
            name="fk_thermal_capture_thermal_sensor",
        ),
    )
    op.create_index("ix_thermal_capture_grow_time", "thermal_capture", ["grow_id", "captured_at"])
