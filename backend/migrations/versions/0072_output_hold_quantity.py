"""`OutputHold.quantity` grenzt eine Reservierung auf ihre eigene Messgrösse ein (WP-472).

Siehe `automation/models.py::OutputHold` für die Begründung (Vorfall: eine
Feuchte-Empfehlung sperrte eine Stunde lang auch den Temperatur-PID desselben Geräts).

Revision ID: 0072_output_hold_quantity
Revises: 0071_device_output_keeps_history
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0072_output_hold_quantity"
down_revision: str | None = "0071_device_output_keeps_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("output_hold", sa.Column("quantity", sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column("output_hold", "quantity")
