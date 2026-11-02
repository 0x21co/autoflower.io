"""Aufbewahrung von Bildern (Spec §26, §41, ADR-0009, WP-044).

**Eine Regel, die Bilder löscht, ist eine Entscheidung über Datenverlust.** Sie steht darum
in einem eigenen Modul mit einem eigenen Paket — und nicht als Nebenwirkung in dem über das
Aufnehmen.

Der Anlass: eine Intervallaufnahme im Zehn-Minuten-Takt sind rund 4.500 Bilder je Grow. Ohne
Regel läuft das Volume voll, und zwar leise — der erste, der es merkt, ist die Datenbank, die
nicht mehr schreiben kann.

**Was bleibt, und warum:**

* `REFERENCE` — der tägliche Vergleichspunkt (§26). Der Vergleich „vor drei Wochen gegen
  heute" hängt daran; sie zu löschen hiesse, die Frage unbeantwortbar zu machen, für die
  die Kamera aufgestellt wurde.
* `MANUAL` — jemand hat den Auslöser gedrückt. Ein Mensch, der ein Bild macht, hat einen
  Grund, und die Anlage kennt ihn nicht.
* **Alles mit einem Ereignis** (`event_id`) — „so sah es aus, als ich das notiert habe" (§16,
  §25). Das ist Teil der Geschichte des Grows (§41).
* **Ein Bild je Kalendertag und Kamera**, auch aus dem Intervall. Ein Timelapse ohne
  Rohmaterial wäre sonst nach der Aufbewahrungszeit leer; ein Bild am Tag trägt den Verlauf
  weiter, und genau darum geht es bei einem Grow über zwölf Wochen.

**Was geht:** `INTERVAL`-Bilder, die älter sind als die eingestellte Frist und nicht das
erste ihres Tages sind.

**Vorgabe ist aus.** `image_retention_days = 0` heisst „nichts löschen" — dieselbe Haltung
wie bei den Sicherheitsgrenzen: eine nicht gesetzte Grenze wird nicht geprüft, und ein
geratener Vorgabewert löscht Daten, die niemand freigegeben hat. Dass die Platte trotzdem
nicht still vollläuft, ist Sache von `GET /health`, nicht dieser Datei.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from media.models import Image, ImageKind
from media.storage import ImageStore

log = get_logger(__name__)

KEPT_KINDS: frozenset[ImageKind] = frozenset({ImageKind.REFERENCE, ImageKind.MANUAL})
"""Arten, die die Aufbewahrung **nie** anfasst. Die Begründung steht im Modul-Docstring."""


@dataclass(frozen=True, slots=True)
class Plan:
    """Was die Aufbewahrung tun würde — **bevor** sie es tut.

    Als eigenes Ergebnis, damit `GET /images/retention` dieselbe Rechnung zeigen kann, die
    `apply` ausführt. Eine Vorschau, die anders rechnet als der Vollzug, ist schlimmer als
    keine: sie erzeugt Vertrauen in eine Zahl, die nicht stimmt.
    """

    cutoff: datetime
    doomed: list[Image] = field(default_factory=list)
    kept_daily: int = 0
    """Wie viele alte Intervallbilder als Tagesbild stehen bleiben."""

    protected: int = 0
    """Wie viele alte Bilder aus einem anderen Grund bleiben (Art oder Ereignis)."""

    @property
    def count(self) -> int:
        return len(self.doomed)

    @property
    def bytes_freed(self) -> int:
        return sum(image.size_bytes for image in self.doomed)


async def plan(
    session: AsyncSession,
    *,
    keep_days: int,
    now: datetime,
    zone: tzinfo,
    grow_id: str | None = None,
) -> Plan:
    """Rechnet, welche Bilder gehen würden.

    `keep_days <= 0` heisst „nichts löschen" und liefert einen leeren Plan — ohne die
    Datenbank zu befragen: eine Aufbewahrung, die abgeschaltet ist, soll auch nichts kosten.

    **Der Kalendertag ist Ortszeit.** Ein „Bild je Tag" nach UTC wäre in Mitteleuropa im
    Sommer der Zeitraum von 02:00 bis 02:00 — und das erste Bild des Tages wäre eines aus
    der Nacht, in der die Lampe aus war. Dieselbe Falle wie beim Lichtplan (WP-021b).
    """
    if keep_days <= 0:
        return Plan(cutoff=now)

    cutoff = now - timedelta(days=keep_days)
    query = select(Image).where(Image.captured_at < cutoff).order_by(Image.captured_at)
    if grow_id is not None:
        query = query.where(Image.grow_id == grow_id)
    old = list((await session.scalars(query)).all())

    doomed: list[Image] = []
    kept_daily = 0
    protected = 0
    seen_days: set[tuple[str, str]] = set()
    for image in old:
        if image.kind in KEPT_KINDS or image.event_id is not None:
            protected += 1
            continue
        day = image.captured_at.astimezone(zone).date().isoformat()
        marker = (image.camera_id or "", day)
        if marker not in seen_days:
            # Das erste Bild des Tages bleibt: ein Timelapse ohne Rohmaterial wäre nach der
            # Aufbewahrungszeit leer, und ein Bild am Tag trägt den Verlauf weiter.
            seen_days.add(marker)
            kept_daily += 1
            continue
        doomed.append(image)

    return Plan(cutoff=cutoff, doomed=doomed, kept_daily=kept_daily, protected=protected)


async def apply(
    session: AsyncSession,
    *,
    store: ImageStore,
    found: Plan,
) -> int:
    """Löscht, was der Plan nennt. Liefert die Zahl der gelöschten Bilder.

    **Erst die Zeile, dann die Datei** — und das ist eine Entscheidung, keine Reihenfolge aus
    Bequemlichkeit. Bricht der Vorgang dazwischen ab, bleibt eine Datei ohne Zeile: sie kostet
    Platz und ist über `GET /images/orphans` auffindbar. Andersherum bliebe eine **Zeile ohne
    Datei** — ein Bild, das die Liste verspricht und der Abruf nicht liefern kann. Von zwei
    unvollständigen Zuständen ist der harmlosere zu wählen (ADR-0009).
    """
    if not found.doomed:
        return 0

    paths = [image.path for image in found.doomed]
    for image in found.doomed:
        await session.delete(image)
    await session.flush()

    for path in paths:
        store.remove(path)

    log.info(
        "Bilder nach Aufbewahrungsfrist entfernt",
        extra={
            "anzahl": len(paths),
            "bytes": found.bytes_freed,
            "tagesbilder_behalten": found.kept_daily,
            "geschuetzt": found.protected,
        },
    )
    return len(paths)
