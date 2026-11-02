"""Gemeinsame Bausteine der ORM-Modelle."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

JsonDict = dict[str, Any]


def new_id() -> str:
    """Neue ID. UUID4 als Text — Nodes und Exporte sollen IDs lesbar mitführen."""
    return str(uuid.uuid4())


class UUIDPrimaryKey:
    """Mixin: Text-UUID als Primärschlüssel."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)


class SlugPrimaryKey:
    """Mixin: sprechender Schlüssel, z. B. `exhaust-main` aus Spec §10."""

    id: Mapped[str] = mapped_column(String(64), primary_key=True)


class Timestamped:
    """Mixin: Anlage- und Änderungszeit, von der Datenbank gesetzt."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class HasMetadata:
    """Mixin: freies JSON-Feld für plugin-spezifische Zusatzangaben.

    Damit können Plugins (Spec §60) Felder mitführen, ohne dass der Kern eine
    Migration braucht.
    """

    extra: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
