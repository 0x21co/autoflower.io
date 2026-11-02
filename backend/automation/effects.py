"""Wirkungsmessung (Spec §51, §2).

Spec §51 verlangt, dass jede Aktion ausgewertet wird:

```
ACTION   Exhaust 40 → 55 %
BEFORE   RH 63.1 %
AFTER 15 MIN  RH 59.8 %
RESULT   -3.3 %
Effectiveness  High
```

Das ist die Grundlage für alles, was danach kommt: der Digital Twin (§50) lernt daraus,
wie diese Box reagiert, die adaptive Regelung (§52) nutzt es, und der Grow Report (§41)
zählt, wie viele Eingriffe etwas gebracht haben.

## Welche Größe gemessen wird

**Nicht aus dem Gerätetyp geraten.** Ob eine Abluft die Feuchte oder die Temperatur
senkt, hängt vom Aufbau ab — und `Device.type` ist ein freies Textfeld. Gemessen wird
stattdessen die Größe, **wegen der gehandelt wurde**: sie steht als
`observations["trigger"]` im Audit-Eintrag. Das ist die ehrliche Wahl, denn genau diese
Größe sollte sich ändern.

Fehlt der Auslöser (etwa bei einer manuellen Aktion), wird nichts eingetragen. Eine
erfundene Bezugsgröße wäre schlimmer als eine Lücke: sie würde später als Beleg
benutzt.

## Bewertung

`effectiveness` ist bewusst eine grobe Einordnung, keine Note. Mit belastbarem Digital
Twin wird gegen dessen grow- und gerätespezifische Erwartung gemessen. Unter vier
Stichproben bleibt die Faustregel aus `EFFECT_PER_OUTPUT_POINT` sichtbar als Rückfall.
"""

from __future__ import annotations

import enum
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from automation.models import ActionOutcome, AuditEntry
from core.clock import Clock
from core.logging import get_logger
from sensors.models import Measurement

log = get_logger(__name__)

EFFECT_PER_OUTPUT_POINT = 0.08
"""Erwartete Änderung der Auslösergröße je Prozentpunkt Ausgangsänderung.

Faustregel, keine Physik: eine Erhöhung der Abluft um 20 Prozentpunkte senkt die
Feuchte in einer typischen Box um etwa 1,6 Prozentpunkte. Der Wert dient nur der
groben Einordnung in `high`/`medium`/`low`, solange der Digital Twin keine belastbare
gemessene Erwartung liefert.
"""

MEASUREMENT_TOLERANCE = timedelta(minutes=2)
"""Wie weit ein Messwert vom Bezugszeitpunkt entfernt sein darf.

Bei 10-Sekunden-Intervallen ist das reichlich; bei einem Sensor mit 60-Sekunden-Takt
noch tragfähig. Weiter entfernt wäre es kein „Wert zum Zeitpunkt" mehr.
"""


class Effectiveness(enum.StrEnum):
    """Grobe Einordnung der gemessenen Wirkung."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"
    """Messbar nichts passiert."""

    COUNTERPRODUCTIVE = "counterproductive"
    """Die Größe hat sich in die **falsche** Richtung bewegt.

    Ein eigener Wert, keine Variante von `low`: das ist der interessanteste Fall. Er
    bedeutet entweder, dass die Regel falsch gedacht ist, oder dass etwas anderes
    stärker gegengewirkt hat — beides will man sehen.
    """


@dataclass(frozen=True, slots=True)
class Effect:
    """Gemessene Wirkung einer Aktion."""

    quantity: str
    before: float
    after: float
    output_change: float
    effectiveness: Effectiveness
    expected_delta: float | None = None
    expected_uncertainty: float | None = None
    model_id: str | None = None
    model_samples: int | None = None

    @property
    def delta(self) -> float:
        return self.after - self.before

    def to_json(self) -> dict[str, float | int | str]:
        result: dict[str, float | int | str] = {
            "quantity": self.quantity,
            "before": round(self.before, 3),
            "after": round(self.after, 3),
            "delta": round(self.delta, 3),
            "output_change": round(self.output_change, 2),
        }
        if self.expected_delta is not None:
            result["expected_delta"] = round(self.expected_delta, 3)
            result["expected_uncertainty"] = round(self.expected_uncertainty or 0.0, 3)
            if self.model_id is not None:
                result["model_id"] = self.model_id
            if self.model_samples is not None:
                result["model_samples"] = self.model_samples
            result["rating_source"] = "digital_twin"
        else:
            result["rating_source"] = "fallback"
        return result

    def describe(self) -> str:
        """Format wie in Spec §51."""
        return (
            f"{self.quantity} {self.before:.1f} → {self.after:.1f} "
            f"({self.delta:+.1f}) · {self.effectiveness.value}"
        )


def rate(
    delta: float,
    output_change: float,
    expected_direction: int,
    *,
    expected_delta: float | None = None,
) -> Effectiveness:
    """Ordnet eine gemessene Änderung ein.

    `expected_direction` ist `-1`, wenn die Größe sinken sollte, `+1`, wenn sie steigen
    sollte. Er ergibt sich aus der Richtung der Ausgangsänderung und der Frage, ob das
    Gerät die Größe erhöht oder senkt — und genau das weiss die Plattform noch nicht.
    Deshalb wird er übergeben, statt hier geraten zu werden.
    """
    if output_change == 0.0:
        return Effectiveness.NONE

    if expected_delta is not None and abs(expected_delta) > 1e-9:
        learned_direction = 1 if expected_delta > 0.0 else -1
        achieved = delta * learned_direction
        expected = abs(expected_delta)
    else:
        achieved = delta * expected_direction
        expected = abs(output_change) * EFFECT_PER_OUTPUT_POINT

    if achieved < -expected * 0.25:
        return Effectiveness.COUNTERPRODUCTIVE
    if achieved < expected * 0.25:
        return Effectiveness.NONE
    if achieved < expected * 0.75:
        return Effectiveness.LOW
    if achieved < expected * 1.5:
        return Effectiveness.MEDIUM
    return Effectiveness.HIGH


@dataclass(frozen=True, slots=True)
class EffectExpectation:
    """Gelernte Erwartung, ohne Abhängigkeit der Automation von der AI-Schicht."""

    model_id: str
    expected_delta: float
    uncertainty: float
    samples: int


ExpectationProvider = Callable[
    [AsyncSession, str, str, str, float], Awaitable[EffectExpectation | None]
]
Learner = Callable[[AsyncSession, str, datetime], Awaitable[object]]


class EffectEvaluator:
    """Trägt die Wirkung abgelaufener Aktionen nach."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        expectation_provider: ExpectationProvider | None = None,
        learner: Learner | None = None,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._expectation_provider = expectation_provider
        self._learner = learner

    async def evaluate_pending(self, limit: int = 200) -> list[str]:
        """Bewertet alle Aktionen, deren Fenster abgelaufen ist.

        Liefert die IDs der bewerteten Einträge. Ein Eintrag wird höchstens einmal
        bewertet: `effectiveness` dient als Markierung.
        """
        now = self._clock.now()
        evaluated: list[str] = []
        changed_grows: set[str] = set()

        async with self._sessions() as session:
            candidates = (
                await session.scalars(
                    select(AuditEntry)
                    .where(
                        AuditEntry.effectiveness.is_(None),
                        AuditEntry.effect_window_s.is_not(None),
                        # Nur ausgeführte Aktionen haben eine Wirkung. Eine blockierte
                        # zu bewerten wäre sinnlos — und würde die Statistik verfälschen.
                        AuditEntry.outcome.in_((ActionOutcome.APPLIED, ActionOutcome.CLAMPED)),
                    )
                    .order_by(AuditEntry.occurred_at)
                    .limit(limit)
                )
            ).all()

            for entry in candidates:
                window = timedelta(seconds=entry.effect_window_s or 0)
                if entry.occurred_at + window > now:
                    continue
                effect = await self._measure(session, entry)
                if effect is None:
                    # Nichts messbar: `effectiveness` bleibt leer, damit ein späterer
                    # Lauf es erneut versuchen kann, sobald Messwerte da sind.
                    continue
                entry.effect = effect.to_json()
                entry.effectiveness = effect.effectiveness.value
                evaluated.append(entry.id)
                if entry.grow_id is not None:
                    changed_grows.add(entry.grow_id)

            if evaluated:
                if self._learner is not None:
                    for grow_id in sorted(changed_grows):
                        await self._learner(session, grow_id, now)
                await session.commit()
                log.info("Wirkung nachgetragen", extra={"entries": len(evaluated)})
        return evaluated

    async def _measure(self, session: AsyncSession, entry: AuditEntry) -> Effect | None:
        """Liest die Auslösergröße vor und nach der Aktion."""
        quantity = entry.observations.get("trigger")
        if not isinstance(quantity, str) or not entry.grow_id:
            return None

        before = entry.observations.get("trigger_value")
        if not isinstance(before, int | float) or isinstance(before, bool):
            before = await self._value_at(session, entry.grow_id, quantity, entry.occurred_at)
        if before is None:
            return None

        window = timedelta(seconds=entry.effect_window_s or 0)
        after = await self._value_at(session, entry.grow_id, quantity, entry.occurred_at + window)
        if after is None:
            return None

        from_output = _as_float(entry.value_before.get("output")) or 0.0
        to_output = _as_float(entry.value_after.get("output")) or 0.0
        output_change = to_output - from_output

        # Die erwartete Richtung: mehr Ausgang soll die Auslösergröße in die Richtung
        # bewegen, die den Trigger auflöst. Ausgelöst wurde, weil der Wert zu hoch war
        # (mehr Ausgang → Wert soll sinken) oder zu niedrig (Wert soll steigen). Welcher
        # Fall vorliegt, steht nicht im Eintrag — deshalb wird er aus der Bewegung des
        # Ausgangs abgeleitet und in `observations` dokumentiert.
        direction = -1 if output_change > 0 else 1

        expectation: EffectExpectation | None = None
        if self._expectation_provider is not None:
            expectation = await self._expectation_provider(
                session,
                entry.grow_id,
                entry.subject_id,
                quantity,
                output_change,
            )

        return Effect(
            quantity=quantity,
            before=float(before),
            after=after,
            output_change=output_change,
            effectiveness=rate(
                after - float(before),
                output_change,
                direction,
                expected_delta=expectation.expected_delta if expectation else None,
            ),
            expected_delta=expectation.expected_delta if expectation else None,
            expected_uncertainty=expectation.uncertainty if expectation else None,
            model_id=expectation.model_id if expectation else None,
            model_samples=expectation.samples if expectation else None,
        )

    async def _value_at(
        self, session: AsyncSession, grow_id: str, quantity: str, moment: datetime
    ) -> float | None:
        """Messwert einer Größe zu einem Zeitpunkt, innerhalb der Toleranz."""
        value = await session.scalar(
            select(Measurement.value)
            .where(
                Measurement.grow_id == grow_id,
                Measurement.sensor_type_id == quantity,
                Measurement.quality > 0.0,
                Measurement.time >= moment - MEASUREMENT_TOLERANCE,
                Measurement.time <= moment + MEASUREMENT_TOLERANCE,
            )
            .order_by(func.abs(func.extract("epoch", Measurement.time - moment)))
            .limit(1)
        )
        return float(value) if value is not None else None


def _as_float(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None
