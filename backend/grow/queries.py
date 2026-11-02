"""Wiederverwendete Abfragen zur Grow-Domäne.

Hier steht, was „die aktuelle Phase" heisst — an **einer** Stelle. Vorher stand
dieselbe Abfrage in vier Modulen, und alle vier hatten denselben Fehler.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import GrowPhase

UTC_ZONE = ZoneInfo("UTC")
"""Vorgabe, wenn ein Aufrufer keine Zeitzone übergibt (settings.zone, WP-310)."""

if TYPE_CHECKING:
    from sensors.metrics import TargetRange

# **`sensors.metrics` wird erst in der Funktion importiert, nicht hier oben.**
# `sensors/metrics.py` importiert seinerseits `current_phase` aus diesem Modul; ein
# Import auf Modulebene ergäbe einen Zyklus, und der zeigt sich erst beim Start der
# Anwendung — mypy und ruff sehen ihn nicht.


def current_phase_query(grow_id: str) -> Select[tuple[GrowPhase]]:
    """Die laufende Phase eines Grows.

    Laufend heisst: **gestartet** und nicht beendet. Das `started_at is not None` ist
    der wesentliche Teil — ohne es zählt auch eine geplante, nie begonnene Phase als
    laufend. Da nach Ordnungszahl absteigend sortiert wird, gewinnt dann die *letzte*
    geplante Phase, und ein Grow würde von Tag eins an gegen die Zielwerte der
    Blütephase gemessen. Der Fehler ist still: Stability Score, Alerts und Regeln
    arbeiten mit den falschen Zahlen, ohne dass etwas auffällt.

    Absteigend nach Ordnungszahl: laufen durch einen manuellen Eingriff zwei Phasen
    gleichzeitig, gilt die weiter fortgeschrittene.
    """
    return (
        select(GrowPhase)
        .where(
            GrowPhase.grow_id == grow_id,
            GrowPhase.started_at.is_not(None),
            GrowPhase.ended_at.is_(None),
        )
        .order_by(GrowPhase.ordinal.desc())
    )


async def current_phase(session: AsyncSession, grow_id: str) -> GrowPhase | None:
    """Die laufende Phase, oder `None`.

    `None` ist ein gültiger Zustand: ein Grow ohne Phasen hat keine Zielbereiche, und
    dann wird nichts gegen erfundene Werte gemessen (Spec §12).
    """
    phase: GrowPhase | None = await session.scalar(current_phase_query(grow_id))
    return phase


def phase_day(phase: GrowPhase, now: datetime) -> int:
    """Der wievielte Tag einer Phase — **ab 0**, wie die Rampen zählen (WP-082).

    Die Oberfläche zeigt „Tag 1" für den ersten Tag; die Rampen im Template setzen ihre
    erste Stützstelle auf `day: 0`. Beides ist für sich richtig, und die Umrechnung
    gehört an genau eine Stelle — sonst rechnet die eine Hälfte des Systems mit dem
    Anzeigetag und die andere mit dem Rampentag, und der Unterschied ist ein ganzer Tag
    Sollwertverlauf.
    """
    if phase.started_at is None:
        return 0
    return max(0, (now - phase.started_at).days)


@dataclass(frozen=True)
class LightState:
    """Ob es gerade hell ist — und woher wir das wissen (WP-088).

    **Die Herkunft gehört mit ausgeliefert.** „Hell" aus einem Lichtsensor ist eine
    Messung; „hell" aus dem Lichtplan ist eine Annahme darüber, dass jemand die
    Zeitschaltuhr so gestellt hat, wie es im Plan steht. Beides ist brauchbar, aber wer
    einen nächtlichen Alarm erklären soll, muss den Unterschied sehen.
    """

    lights_on: bool
    source: str
    """`sensor`, `schedule` oder `dark` — für die Anzeige und fürs Protokoll."""

    def describe(self) -> str:
        wie = {
            "sensor": "gemessen",
            "schedule": "aus dem Lichtplan der Phase",
            "dark": "die Phase hat keinen Lichtplan",
        }.get(self.source, self.source)
        return f"{'hell' if self.lights_on else 'dunkel'} ({wie})"


LIGHT_SENSOR_TYPES = ("ppfd", "light")
"""Messgrössen, aus denen sich „das Licht ist an" ablesen lässt, in dieser Reihenfolge."""

LIGHT_ON_THRESHOLD = {"ppfd": 20.0, "light": 500.0}
"""Ab wann ein Messwert „an" heisst.

Nicht `> 0`: ein Lichtsensor sieht auch nachts Restlicht — eine Kontroll-LED, ein
Spalt in der Zeltnaht. Die Schwellen liegen deutlich über solchem Streulicht und
deutlich unter allem, was eine Pflanzenlampe erzeugt.
"""


async def light_state(
    session: AsyncSession,
    grow_id: str,
    phase: GrowPhase | None,
    now: datetime,
    zone: ZoneInfo = UTC_ZONE,
) -> LightState:
    """Ist das Licht gerade an?

    In dieser Reihenfolge:

    1. **Ein Lichtsensor mit frischem Wert** — eine Messung schlägt jede Annahme.
    2. **Der Lichtplan der Phase.** Der Normalfall in einer Anlage, die das Licht nicht
       selbst schaltet: die Zeitschaltuhr gehört dem Benutzer, der Plan sagt, wie sie
       gestellt sein soll.
    3. **Kein Lichtplan heisst dunkel.** Trocknung und Fermentation sind dunkel, und
       zwar ausdrücklich — dieselbe Lesart wie in der Regelsynthese (WP-084).

    **Nicht über den Gerätezustand**, obwohl die Automationsengine das tut. Sie darf
    das: sie schaltet die Lampe selbst. Eine Anlage, die nur beobachtet, hat oft gar
    kein Lichtgerät — dort wäre „kein Gerät an, also dunkel" das ganze Jahr über falsch.

    **`zone` ist die Ortszeit der Anlage** (`Settings.zone`, WP-310) — "Licht an 18:00"
    im Lichtplan ist Ortszeit gemeint, nicht UTC. Der Fehler, den ein fehlendes `zone`
    macht, sieht niemand am Code: ein Lichtplan lief in Mitteleuropa im Sommer zwei
    Stunden zu spät an, und zwei zu früh aus — sichtbar nur an der Pflanze, nicht am
    Server.
    """
    from sensors.models import Sensor

    for sensor_type in LIGHT_SENSOR_TYPES:
        sensor = await session.scalar(
            select(Sensor)
            .where(
                Sensor.grow_id == grow_id,
                Sensor.sensor_type_id == sensor_type,
                Sensor.enabled.is_(True),
                Sensor.last_value.is_not(None),
                Sensor.last_seen_at.is_not(None),
            )
            .order_by(Sensor.last_seen_at.desc())
            .limit(1)
        )
        if sensor is None or sensor.last_seen_at is None or sensor.last_value is None:
            continue
        if (now - sensor.last_seen_at).total_seconds() > sensor.stale_after_s:
            # Ein veralteter Wert ist keine Messung mehr. Weiter zum Lichtplan, statt
            # eine Stunde alte Helligkeit für die jetzige auszugeben.
            continue
        return LightState(sensor.last_value >= LIGHT_ON_THRESHOLD[sensor_type], "sensor")

    if phase is None:
        return LightState(True, "schedule")

    from automation.lighting import schedule_from

    try:
        schedule = schedule_from(dict(phase.light_schedule))
    except (ValueError, TypeError):
        # Ein unlesbarer Plan ist kein Grund, die Nacht auszurufen: er wird an anderer
        # Stelle gemeldet, und „hell" ist hier die harmlosere Annahme — sie führt zu
        # den engeren Tag-Zielbereichen, also eher zu einem Alarm zu viel.
        return LightState(True, "schedule")

    if schedule is None:
        return LightState(False, "dark")
    return LightState(schedule.output_at(now.astimezone(zone)) > 0.0, "schedule")


@dataclass(frozen=True)
class ActiveTargets:
    """Die Zielbereiche, die **jetzt** gelten — mit allem, was dazu nötig war (WP-088).

    Eine Stelle für eine Frage, die vorher an vier Orten beantwortet wurde: Alarme,
    Dashboard, Stability Score und Grow Report. Drei davon lasen die rohen Werte der
    Phase, und keiner von ihnen wusste, ob das Licht an ist. Die vierte (die
    Regelsynthese) rechnete es selbst — und kam deshalb auf andere Zahlen.
    """

    ranges: dict[str, TargetRange]
    """Was **jetzt** gilt — für Alarme, Dashboard und Anzeige."""

    day_ranges: dict[str, TargetRange]
    night_ranges: dict[str, TargetRange]
    """Beide Fassungen, für Auswertungen über einen **Zeitraum**.

    Ein Anteil „im Zielbereich" über 24 Stunden lässt sich nicht mit dem Bereich rechnen,
    der gerade gilt: die Hälfte der Messwerte stammt aus der anderen Hälfte des Tages.
    Wer über einen Zeitraum rechnet, braucht beide und teilt die Werte auf.
    """

    phase: GrowPhase | None
    day: int | None
    light: LightState

    @property
    def phase_name(self) -> str | None:
        return self.phase.name if self.phase is not None else None


async def active_targets(
    session: AsyncSession, grow_id: str, now: datetime, zone: ZoneInfo = UTC_ZONE
) -> ActiveTargets:
    """Zielbereiche der laufenden Phase, für **diesen Tag** und **diese Tageszeit**.

    Drei Schritte, und jeder einzelne war vorher irgendwo vergessen worden:

    1. **Rampe** — in der späten Blüte wandert der Zielwert über die Wochen nach unten.
    2. **Tag oder Nacht** — nachts gilt ein anderer Zielbereich, sofern die Phase einen
       nennt. Ausgewertet in `zone` (Ortszeit der Anlage), nicht UTC — siehe `light_state`.
    3. `_night`-Einträge raus, damit nichts übrigbleibt, wozu es keinen Messwert gibt.
    """
    from grow.phase_templates import merge_night_targets, targets_for_day
    from sensors.metrics import parse_targets

    phase = await current_phase(session, grow_id)
    light = await light_state(session, grow_id, phase, now, zone)
    if phase is None:
        return ActiveTargets(
            ranges={}, day_ranges={}, night_ranges={}, phase=None, day=None, light=light
        )

    day = phase_day(phase, now)
    interpolated = targets_for_day(dict(phase.targets), dict(phase.ramps), day)
    day_ranges = parse_targets(merge_night_targets(interpolated, lights_on=True))
    night_ranges = parse_targets(merge_night_targets(interpolated, lights_on=False))
    return ActiveTargets(
        ranges=day_ranges if light.lights_on else night_ranges,
        day_ranges=day_ranges,
        night_ranges=night_ranges,
        phase=phase,
        day=day,
        light=light,
    )
