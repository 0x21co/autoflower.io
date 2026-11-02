"""Einstellungen, die zur Laufzeit aus der Datenbank kommen (WP-118, Spec §35).

**Die Vorgabe kommt aus der `.env`, die Änderung aus der Oberfläche.** Beim Start liest
die Anlage ihre Datei wie bisher; danach legt sie darüber, was in `app_setting` steht.
Was dort nicht steht, bleibt bei der Datei — so hat ein Betreiber mit Serverzugang
weiterhin seinen gewohnten Weg, und ein Kunde ohne Shell überhaupt einen.

**Die Grenze ist eine feste Liste.** Nur was in `AENDERBAR` steht, lässt sich über die
Oberfläche setzen. Alles, was den Start betrifft — Datenbankadresse, Ports,
Anmeldepflicht, Node-Token-Pflicht —, bleibt draussen: wer das zur Laufzeit ändern
könnte, könnte sich aussperren oder die Anlage von ihren Daten trennen. Eine Liste im
Code ist dabei richtiger als eine Prüfung in der Datenbank; sie lässt sich nicht durch
einen Schreibzugriff erweitern.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from sqlalchemy import DateTime, String, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from core.config import Settings
from core.database import Base
from core.logging import get_logger

JsonValue = str | int | float | bool | None
"""Was in einer Einstellung stehen darf — ein einzelner Wert, keine Struktur.

Bewusst eng: eine Einstellung, die ein verschachteltes Objekt traegt, waere eine
Konfigurationsdatei in einer Datenbankzeile, und die Whitelist koennte ihren Inhalt
nicht mehr pruefen.
"""

log = get_logger(__name__)


class AppSetting(Base):
    """Eine zur Laufzeit gesetzte Einstellung.

    **Ohne `Timestamped`, mit einem eigenen `updated_at`.** Das gemeinsame Mixin bringt
    `created_at` mit — für eine Einstellung ist das eine Angabe ohne Aussage: wann sie
    zuerst gesetzt wurde, interessiert niemanden, wann zuletzt, sehr wohl. Der erste
    Anlauf erbte das Mixin trotzdem, und weil die Migration nur `updated_at` anlegt,
    stimmten Modell und Schema nicht überein — jede Abfrage scheiterte an einer Spalte,
    die es nicht gab.
    """

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


AENDERBAR: Final[frozenset[str]] = frozenset(
    {
        # **Die Grundsatzentscheidung: betreibt diese Anlage schaltbare Geräte?** (WP-147)
        # Sie gehört hierher und nicht in die `.env`, weil sie kein Startparameter ist,
        # sondern eine Aussage über die Hardware im Zelt — und die ändert sich, wenn
        # jemand Relais nachrüstet, nicht beim Neustart des Servers.
        "geraetesteuerung",
        # Backup-Zeitplan, Ziel und Aufbewahrung (WP-463a). Der USB-Datentraeger selbst
        # wird ueber den Host-Dienst verwaltet, nicht ueber eine Einstellung.
        "backup_enabled",
        "backup_cron",
        "backup_keep",
        "backup_target",
        "backup_media",
        "backup_notify",
        # Speicherort für Kamerabilder (WP-515) — derselbe Stick wie beim Backup, verwaltet
        # über dieselbe Oberfläche (Backup → USB-Stick).
        "media_target",
    }
)
"""Was sich über die Oberfläche ändern lässt — abschliessend."""


async def lade(session: AsyncSession) -> dict[str, JsonValue]:
    """Liest alle gültigen Übersteuerungen. Unbekannte Schlüssel werden übergangen.

    Übergangen und nicht als Fehler behandelt: ein Schlüssel, der einmal erlaubt war und
    es nicht mehr ist, darf den Start nicht verhindern — er hat dann schlicht keine
    Wirkung mehr.
    """
    rows = (await session.execute(select(AppSetting.key, AppSetting.value))).all()
    return {key: value for key, value in rows if key in AENDERBAR}


def anwenden(settings: Settings, uebersteuerungen: dict[str, JsonValue]) -> Settings:
    """Legt die Übersteuerungen über die Einstellungen und gibt das Ergebnis zurück.

    **Eine neue Instanz, keine veränderte.** `Settings` ist `frozen=True`, und das ist
    eine bewusste Entscheidung: niemand soll die Konfiguration einer laufenden Anlage
    unter der Hand verbiegen können. Der erste Anlauf dieses Pakets hat genau das
    versucht — `setattr` scheiterte still, der Wert stand in der Datenbank und wirkte
    nirgends. Eine Einstellung, die sich speichern lässt und nichts tut, ist schlimmer
    als eine, die es nicht gibt.

    Wer das Ergebnis benutzen will, muss es also **weiterreichen** (siehe
    `AppContext.uebernimm_einstellungen`) — und genau das macht sichtbar, wer die
    Konfiguration festhält.

    Ungültige Werte werden übergangen, nicht abgelehnt: sie können aus einer älteren
    Version stammen, und dann gilt weiter, was in der Datei steht.
    """
    gueltig = {key: wert for key, wert in uebersteuerungen.items() if key in AENDERBAR}
    if not gueltig:
        return settings
    try:
        return settings.model_copy(update=gueltig)
    except (ValueError, TypeError) as error:
        log.warning("Einstellungen übergangen", extra={"fehler": str(error)})
        return settings


async def speichere(session: AsyncSession, key: str, value: JsonValue) -> None:
    """Schreibt eine Übersteuerung. Wirft `KeyError` bei unerlaubtem Schlüssel."""
    if key not in AENDERBAR:
        raise KeyError(key)
    statement = pg_insert(AppSetting).values(key=key, value=value)
    await session.execute(
        statement.on_conflict_do_update(index_elements=["key"], set_={"value": value})
    )
