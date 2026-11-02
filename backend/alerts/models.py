"""Zustellkanäle als Datenmodell (Spec §38, §60, WP-033b).

**Warum eine eigene Tabelle und nicht die Sicherheitsgrenzen** steht in der Migration 0016 und
im Workplan. Der kürzeste Grund: `PUT /safety` ersetzt vollständig, und ein Kanal, der an
einem Aufruf hängt, der Temperaturgrenzen setzt, verschwindet irgendwann mit einer Änderung,
die mit ihm nichts zu tun hat.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import HasMetadata, JsonDict, Timestamped, UUIDPrimaryKey


class NotificationChannel(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein Weg nach draussen (§38).

    Der lokale Kanal steht **nicht** hier: er ist die Datenbankzeile selbst und funktioniert
    ohne Netz (Local First, §2). Was hier steht, kann ausfallen — und genau darum hat es
    Spalten für den letzten Erfolg und den letzten Fehler.
    """

    __tablename__ = "notification_channel"
    __table_args__ = (Index("ix_notification_channel_grow", "grow_id", "enabled"),)

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None
    )
    """Für welchen Grow — oder `NULL` für alle.

    Eine Anlage mit drei Zelten hat meist **einen** Weg nach draussen, nicht drei.
    """

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    """Wie der Kanal in der Oberfläche heisst. „Telefon von Thomas" sagt mehr als
    `webhook-2`."""

    channel_type: Mapped[str] = mapped_column(String(64), nullable=False)
    """Welcher Anbieter — der Schlüssel aus dem Plugin-Register."""

    config: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Die Angaben des Anbieters (URL, Token, Empfänger).

    **Enthält Geheimnisse.** Sie gehen nicht mit hinaus: der Endpunkt liefert die Schlüssel,
    aber nicht die Werte (§58 — keine Secrets, wo sie nicht hingehören).
    """

    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    min_severity: Mapped[str] = mapped_column(String(16), default="warning", nullable=False)
    """Ab welcher Schwere zugestellt wird.

    Vorgabe `warning`. Wer jede Information aufs Telefon bekommt, schaltet nach drei Tagen die
    Benachrichtigung ab — und dann kommt auch die kritische nicht mehr an. Das ist kein
    Komfortproblem, sondern der häufigste Weg, wie eine Alarmierung nutzlos wird.
    """

    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Wann und warum es zuletzt nicht geklappt hat.

    **Der eigentliche Grund für eine Tabelle statt JSON.** Ein fehlgeschlagener Versand, den
    niemand sieht, sieht aus wie „kein Alarm" (§38) — der gefährlichste Zustand von allen.
    """
