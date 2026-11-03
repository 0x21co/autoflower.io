"""API-Tokens für Agenten (MCP) und Akteur `agent` im Audit Log (ADR-0037, WP-551).

Eine Tabelle `api_token` (nur der Hash des Tokens, nie der Klartext) und ein neuer Wert für
den Enum `actor_type`, damit eine Änderung durch einen Agenten im Audit Log als solche
erkennbar ist und nicht als Benutzer erscheint.

Revision ID: 0082_api_tokens
Revises: 0081_camera_ptz_command
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0082_api_tokens"
down_revision: str | None = "0081_camera_ptz_command"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # `ADD VALUE` darf nicht in einer Transaktion laufen, in der der Wert gleich benutzt wird;
    # hier wird er nur angelegt, der Block macht es unabhängig von der Postgres-Version sicher.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE actor_type ADD VALUE IF NOT EXISTS 'AGENT'")

    scope = sa.Enum("READ", "WRITE", name="token_scope")
    op.create_table(
        "api_token",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(255), nullable=False),
        sa.Column("token_prefix", sa.String(16), nullable=False),
        sa.Column("scope", scope, nullable=False, server_default="READ"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_api_token_hash", "api_token", ["token_hash"], unique=True)
    op.create_index("ix_api_token_user", "api_token", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_api_token_user", table_name="api_token")
    op.drop_index("ix_api_token_hash", table_name="api_token")
    op.drop_table("api_token")
    sa.Enum(name="token_scope").drop(op.get_bind(), checkfirst=True)
    # Ein Enum-Wert lässt sich in Postgres nicht entfernen; `AGENT` bleibt stehen.
