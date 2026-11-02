"""Erste Bildkennzahlen: `canopy_cover` und `growth_rate` (WP-237).

docs/KI_VISION_HARDWAREPLAN.md §10, §19 (G); docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md,
PI-03. Die Kamera wird als Sensor behandelt: ein Bild wird nicht an ein Sprachmodell
geschickt, sondern gemessen — dieselbe Haltung wie `media/quality.py`.

**Excess Green Index (ExG = 2G - R - B), kein trainiertes Modell.** Ein Pixel, bei dem
Grün deutlich über Rot und Blau liegt, gehört mit hoher Wahrscheinlichkeit zur Pflanze —
ein seit Jahrzehnten gebräuchliches, dependency-freies Mass in der Agrarbildverarbeitung
(Woebbecke et al. 1995). Kein neues Paket nötig: Pillow ist über `media/quality.py`
bereits Abhängigkeit.

**Was hier ausdrücklich fehlt, und warum.**

* **Keine Referenzkarte, kein Weissabgleich, keine Registrierung.** Der Hardwareplan
  empfiehlt eine Referenzkarte (§21), aber der Einrichtungsschritt dafür ist WP-236, und
  der ist noch nicht gebaut — es gibt heute kein Bild mit Referenzkarte, das sich lesen
  liesse. Diese erste Fassung misst auf dem unkalibrierten Bild. Absolutwerte sind mit
  Vorsicht zu lesen; `growth_rate` bleibt aussagekräftig, solange Kamera, Zoom und
  Beleuchtung zwischen zwei Aufnahmen nicht wechseln — bei einer fest montierten Kamera
  der Normalfall.
* **Keine automatische Anbindung an den Bild-Ingest.** Die Berechnung ist CPU-Arbeit
  (ein Python-Durchlauf über die Pixel), keine Datenbankabfrage — sie gehört nicht
  ungefragt in den Antwortpfad eines HTTP-Requests (CLAUDE.md §4, „Arbeit, die niemand
  erwartet, gehört nicht in den Request"). `store()` ist bewusst freistehend, damit ein
  späterer Hintergrundjob sie aufrufen kann, ohne den Ingest zu verlangsamen.
* **Nicht an einer echten Bildreihe geprüft.** Die Tests nutzen erzeugte Testbilder mit
  bekannter Pflanzenfläche — es gibt in dieser Umgebung keine echten Grow-Fotos, an
  denen sich die Schwelle validieren liesse (dieselbe Grenze wie bei WP-247/248: kein
  Ersatz für eine Prüfung an echtem Material).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime

from PIL import Image as PILImage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from media import quality
from media.models import Image
from media.storage import ImageStore
from sensors.metrics import UNITS, DerivedMetricsEngine, Metric, MetricValue
from sensors.models import DerivedMetric

ANALYSE_BREITE = 640
"""Dieselbe Grösse und Begründung wie in `media/quality.py`: mehr Pixel tragen keine
zusätzliche Aussage, kosten aber Rechenzeit."""

EXG_SCHWELLE = 20
"""Ab diesem Excess-Green-Wert (`2G - R - B`, Bereich -510..510) gilt ein Pixel als
Pflanze.

**Ein Startwert aus der Literatur, keine kalibrierte Schwelle.** Ohne
Referenzkarten-Weissabgleich (WP-236) und ohne echte Testaufnahmen ist das eine
Näherung. Zu prüfen, sobald beides vorliegt — markiert, nicht verschwiegen
(CLAUDE.md §15).
"""


@dataclass(frozen=True, slots=True)
class CanopyCover:
    """Was an einem Bild zur Pflanzenfläche gemessen wurde."""

    fraction: float
    """Anteil der Bildfläche, 0 bis 1."""
    plant_pixels: int
    total_pixels: int


def measure(data: bytes) -> CanopyCover:
    """Misst die Pflanzenfläche über Excess-Green-Schwellenwert. Wirft `OSError`, wenn
    `data` kein Bild ist."""
    with PILImage.open(io.BytesIO(data)) as bild:
        rgb = bild.convert("RGB")
        if rgb.width > ANALYSE_BREITE:
            hoehe = max(1, round(rgb.height * ANALYSE_BREITE / rgb.width))
            rgb = rgb.resize((ANALYSE_BREITE, hoehe))

        total = rgb.width * rgb.height
        plant = sum(1 for r, g, b in rgb.getdata() if (2 * g - r - b) > EXG_SCHWELLE)
    fraction = plant / total if total else 0.0
    return CanopyCover(fraction=fraction, plant_pixels=plant, total_pixels=total)


async def _growth_rate(
    session: AsyncSession, *, grow_id: str, zone_id: str, moment: datetime, cover_percent: float
) -> MetricValue | None:
    """Vergleicht mit dem letzten `canopy_cover`-Wert derselben Zone vor `moment`.

    `None` ohne einen Vorgänger — eine Wachstumsrate aus einem einzigen Punkt wäre
    erfunden, kein Messwert.
    """
    prior = await session.scalar(
        select(DerivedMetric)
        .where(
            DerivedMetric.grow_id == grow_id,
            DerivedMetric.zone_id == zone_id,
            DerivedMetric.metric == Metric.CANOPY_COVER.value,
            DerivedMetric.time < moment,
        )
        .order_by(DerivedMetric.time.desc())
        .limit(1)
    )
    if prior is None:
        return None
    days = (moment - prior.time).total_seconds() / 86400
    if days <= 0:
        return None
    rate = (cover_percent - prior.value) / days
    return MetricValue(
        metric=Metric.GROWTH_RATE,
        value=round(rate, 3),
        unit=UNITS[Metric.GROWTH_RATE],
        zone_id=zone_id,
        inputs={
            "previous_time": prior.time.isoformat(),
            "previous_canopy_cover": prior.value,
        },
    )


@dataclass(frozen=True, slots=True)
class CanopyResult:
    """Ergebnis eines Speicherversuchs — mit Grund, falls nichts gespeichert wurde."""

    stored: int
    reason: str | None = None


async def store(
    session: AsyncSession, clock: Clock, image: Image, image_store: ImageStore
) -> CanopyResult:
    """Güte prüfen, `canopy_cover` und (falls möglich) `growth_rate` messen und speichern.

    Eine unbrauchbare Aufnahme wird gemeldet, nicht ausgewertet (Akzeptanz WP-237, #1) —
    dieselbe Regel wie beim automatischen Einmessen (`media/quality.py`).
    """
    data = image_store.read(image.path)
    if data is None:
        return CanopyResult(stored=0, reason="image_missing")

    guete = quality.messen(data)
    if not guete.brauchbar:
        return CanopyResult(stored=0, reason=guete.beschreiben())

    cover = measure(data)
    cover_percent = round(cover.fraction * 100, 2)
    zone_id = image.zone_id or ""

    values = [
        MetricValue(
            metric=Metric.CANOPY_COVER,
            value=cover_percent,
            unit=UNITS[Metric.CANOPY_COVER],
            zone_id=zone_id,
            inputs={
                "image_id": image.id,
                "plant_pixels": cover.plant_pixels,
                "total_pixels": cover.total_pixels,
            },
        )
    ]
    rate = await _growth_rate(
        session,
        grow_id=image.grow_id,
        zone_id=zone_id,
        moment=image.captured_at,
        cover_percent=cover_percent,
    )
    if rate is not None:
        values.append(rate)

    engine = DerivedMetricsEngine(session=session, clock=clock)
    written = await engine.store(image.grow_id, values, at=image.captured_at)
    return CanopyResult(stored=written)
