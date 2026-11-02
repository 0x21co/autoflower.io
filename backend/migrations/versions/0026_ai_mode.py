"""AI-Modus als Betriebsart am Grow (WP-085, Spec §3, §12).

`ai_mode_enabled` ist **kein sechstes Autonomie-Level**. `autonomy_level` beantwortet
„wieviel darf die Anlage selbst tun", dieses Feld „woher kommen die Sollwerte". Beide
zusammen ergeben unter anderem den Trockenlauf: Modus an, Level 0-2 - die Regeln werden
erzeugt und angezeigt, geschaltet wird nichts.

`phase_template_id` steht auf `SET NULL`: verschwindet das Template, bleibt der Grow
mitsamt seinen Phasen bestehen. Sie sind Kopien (ADR-0020).

Revision ID: 0026_ai_mode
Revises: 0025_device_role
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026_ai_mode"
down_revision: str | None = "0025_device_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "grow",
        sa.Column("ai_mode_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("grow", sa.Column("phase_template_id", sa.String(length=36), nullable=True))
    op.add_column(
        "grow",
        sa.Column(
            "ai_mode_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.create_foreign_key(
        "fk_grow_phase_template",
        "grow",
        "phase_template",
        ["phase_template_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_grow_phase_template", "grow", type_="foreignkey")
    op.drop_column("grow", "ai_mode_config")
    op.drop_column("grow", "phase_template_id")
    op.drop_column("grow", "ai_mode_enabled")
