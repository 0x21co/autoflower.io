"""Vorschläge von Agenten und OAuth (ADR-0038, WP-558 bis WP-564).

Drei neue Tabellen (`agent_proposal`, `oauth_client`, `oauth_flow`) und drei Spalten an
`api_token`, mit denen ein per OAuth ausgestellter Token seinen Client und seinen
Refresh-Token (nur als Hash) trägt.

Revision ID: 0083_agent_collaboration
Revises: 0082_api_tokens
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0083_agent_collaboration"
down_revision: str | None = "0082_api_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.func.now()


def upgrade() -> None:
    op.add_column("api_token", sa.Column("client_id", sa.String(64), nullable=True))
    op.add_column("api_token", sa.Column("refresh_hash", sa.String(255), nullable=True))
    op.add_column(
        "api_token", sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index("ix_api_token_refresh", "api_token", ["refresh_hash"])

    op.create_table(
        "oauth_client",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("client_name", sa.String(120), nullable=False),
        sa.Column("redirect_uris", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    )
    op.create_index("ix_oauth_client_client_id", "oauth_client", ["client_id"], unique=True)

    op.create_table(
        "oauth_flow",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("redirect_uri", sa.String(500), nullable=False),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("state", sa.String(500), nullable=True),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oauth_flow_hash", "oauth_flow", ["token_hash"], unique=True)

    kind = postgresql.ENUM(
        "SAFETY_LIMITS", "AUTONOMY_LEVEL", name="proposal_kind", create_type=False
    )
    status = postgresql.ENUM(
        "PENDING", "APPROVED", "REJECTED", name="proposal_status", create_type=False
    )
    kind.create(op.get_bind(), checkfirst=True)
    status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "agent_proposal",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("grow_id", sa.String(36), nullable=False),
        sa.Column("kind", kind, nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("proposed_by", sa.String(120), nullable=False),
        sa.Column("status", status, nullable=False, server_default="PENDING"),
        sa.Column("decided_by", sa.String(64), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    )
    op.create_index("ix_agent_proposal_status", "agent_proposal", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_agent_proposal_status", table_name="agent_proposal")
    op.drop_table("agent_proposal")
    op.drop_index("ix_oauth_flow_hash", table_name="oauth_flow")
    op.drop_table("oauth_flow")
    op.drop_index("ix_oauth_client_client_id", table_name="oauth_client")
    op.drop_table("oauth_client")
    op.drop_index("ix_api_token_refresh", table_name="api_token")
    op.drop_column("api_token", "refresh_expires_at")
    op.drop_column("api_token", "refresh_hash")
    op.drop_column("api_token", "client_id")
    sa.Enum(name="proposal_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="proposal_kind").drop(op.get_bind(), checkfirst=True)
