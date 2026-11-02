"""Firmware-Release-Katalog; `node.available_firmware` entfernen (WP-039a, Spec §59).

`node.available_firmware` stand seit WP-019 in der Datenbank und wurde nirgends geschrieben —
dieselbe Lage wie `sensor_type.source` vor Migration 0018 oder `Node.token_hash` vor
ADR-0008. Die Antwort auf "welches Update ist verfügbar" kommt jetzt live aus einem
Vergleich zwischen `Node.firmware_version` und den Einträgen hier (`devices/firmware.py`),
nicht aus einer Spalte, die zwei Wahrheiten ermöglicht.

Revision ID: 0021_firmware_release
Revises: 0020_optimization_profile
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_firmware_release"
down_revision: str | None = "0020_optimization_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "firmware_release",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("target", sa.String(length=40), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("binary", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("target", "version", name="uq_firmware_release_target_version"),
    )
    op.create_index(
        op.f("ix_firmware_release_target"), "firmware_release", ["target"], unique=False
    )
    op.drop_column("node", "available_firmware")


def downgrade() -> None:
    op.add_column("node", sa.Column("available_firmware", sa.String(length=40), nullable=True))
    op.drop_index(op.f("ix_firmware_release_target"), table_name="firmware_release")
    op.drop_table("firmware_release")
