"""`thermal_sensor` — Besitz-Verankerung für den Thermal-Ingest (WP-248).

Eigene Tabelle, aufgebaut wie `camera` (0007_camera.py) und aus demselben Grund: ein
Thermalsensor ist eine Quelle, kein Aktor, und die fotospezifischen Felder von `camera`
(Aufnahmeintervall, Nachtruhe, Treiberkonfiguration) passen so wenig wie `Sensor`s
Kalibrierfelder (`offset`/`scale`, `last_value`) — die sind für skalare `Measurement`-Werte
gebaut, nicht für eine Matrix (dieselbe Begründung wie bei `ThermalCapture` selbst,
0046_thermal_capture.py).

`node_id` ist **eindeutig, aber nullable**: ein Sensor kann angelegt sein, bevor er einem
Node zugeordnet ist (wie bei `camera.grow_id`), aber sobald zugeordnet, gehört er genau
einem Node — der Ingest-Endpunkt löst darüber auf (`api/v1/ingest.py`,
`POST /nodes/{node_id}/thermal-captures`), ohne dass die Firmware eine zweite, vom Server
vergebene ID kennen müsste.

`thermal_capture.thermal_sensor_id` (additiv, nullable, `ON DELETE SET NULL`): dieselbe
Nachvollziehbarkeit wie `image.camera_id` — welcher Sensor eine Aufnahme geliefert hat,
ohne dass eine gelöschte Registrierung eine bestehende Aufnahme mitreisst.

Revision ID: 0048_thermal_sensor
Revises: 0047_image_canopy_evaluated_at
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0048_thermal_sensor"
down_revision: str | None = "0047_image_canopy_evaluated_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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
        sa.ForeignKeyConstraint(["node_id"], ["node.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["zone_id"], ["zone.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("node_id", name="uq_thermal_sensor_node"),
    )
    op.create_index("ix_thermal_sensor_grow", "thermal_sensor", ["grow_id"])

    op.add_column("thermal_capture", sa.Column("thermal_sensor_id", sa.String(64), nullable=True))
    op.create_foreign_key(
        "fk_thermal_capture_thermal_sensor",
        "thermal_capture",
        "thermal_sensor",
        ["thermal_sensor_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_thermal_capture_thermal_sensor", "thermal_capture", type_="foreignkey")
    op.drop_column("thermal_capture", "thermal_sensor_id")
    op.drop_index("ix_thermal_sensor_grow", table_name="thermal_sensor")
    op.drop_table("thermal_sensor")
