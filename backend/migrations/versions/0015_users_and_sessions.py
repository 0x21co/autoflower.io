"""Benutzer und Sitzungen (WP-031a, Spec §57, §58, ADR-0013).

`app_user` und `app_session` — mit Präfix, weil `user` und `session` in PostgreSQL heikle
Namen sind: `user` ist ein reserviertes Wort (`SELECT user` liefert den Datenbankbenutzer), und
`session` liest sich in Abfragen wie das Wort aus dem Anwendungscode. Der Präfix kostet vier
Zeichen und erspart eine Klasse von Fehlern, die man erst im Log sieht.

**Der Passwort-Hash ist 255 Zeichen breit**, obwohl die heutige Form 140 braucht: die
Rundenzahl steht im Wert, und ein Wechsel auf argon2 (ADR-0013 hält ihn offen) braucht mehr.
Eine Spalte zu verbreitern ist bei Millionen Zeilen teuer — bei einer Handvoll Benutzer nicht,
aber dann muss jemand daran denken.

Revision ID: 0015_users_and_sessions
Revises: 0014_recommendation_action
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_users_and_sessions"
down_revision: str | None = "0014_recommendation_action"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_user",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum("VIEWER", "OPERATOR", "ADMIN", "OWNER", name="user_role"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_app_user_name", "app_user", ["name"], unique=True)

    op.create_table(
        "app_session",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_app_session_user", "app_session", ["user_id", "expires_at"])
    op.create_index("ix_app_session_token", "app_session", ["token_hash"])


def downgrade() -> None:
    op.drop_index("ix_app_session_token", table_name="app_session")
    op.drop_index("ix_app_session_user", table_name="app_session")
    op.drop_table("app_session")
    op.drop_index("ix_app_user_name", table_name="app_user")
    op.drop_table("app_user")
    sa.Enum(name="user_role").drop(op.get_bind())
