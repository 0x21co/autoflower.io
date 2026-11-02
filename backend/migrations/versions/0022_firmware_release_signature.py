"""ECDSA-Signatur an Firmware-Releases (WP-039b, ADR-0018, Spec §59).

Ohne Signatur nimmt kein Node ein Update an (WP-027b). Die Spalte ist absichtlich nicht
nullable: ein Release, das vor WP-039b entstanden ist, gibt es nicht — WP-039a wurde in
derselben Ausbaustufe eingeführt, es existieren keine Bestandsdaten, die migriert werden
müssten.

Revision ID: 0022_firmware_release_signature
Revises: 0021_firmware_release
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_firmware_release_signature"
down_revision: str | None = "0021_firmware_release"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "firmware_release", sa.Column("signature", sa.Text(), nullable=False, server_default="")
    )
    op.alter_column("firmware_release", "signature", server_default=None)


def downgrade() -> None:
    op.drop_column("firmware_release", "signature")
