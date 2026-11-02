"""Das eine AC-Infinity-Konto der Anlage (WP-332).

Ein Konto für das ganze System statt Zugangsdaten je Gerät — siehe
`devices/ac_infinity_account.py` für die Begründung. Höchstens eine Zeile, aber ohne
Datenbank-Constraint dafür: die einzige aufrufende Stelle (`api/v1/ac_infinity.py`)
behandelt „die erste Zeile" als das Konto.

Revision ID: 0056_ac_infinity_account
Revises: 0055_drop_thermal
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0056_ac_infinity_account"
down_revision: str | None = "0055_drop_thermal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ac_infinity_account",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password", sa.String(length=255), nullable=False),
        sa.Column("token", sa.String(length=128), nullable=True),
        sa.Column("token_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("ac_infinity_account")
