"""Simulationsmodus: fortlaufend mitrechnen, was die Klima-Automatik täte (WP-474b).

**Der Auftrag.** Der Betreiber fährt seine Anlage gerade mit einem Referenzgerät
(AC Infinity) und will trotzdem sehen, wie unser Regelsatz entscheiden würde — nicht
als einmalige Auswertung alter Daten, sondern **fortlaufend** und **nicht rückwirkend**:
ab dem Einschalten vorwärts, sichtbar in der Grow-Timeline als „Simulation".

**Kein zweiter Schaltpfad, und zwar strukturell.** Dieses Modul rechnet
(`automation.backtest.replay`, das seinerseits die echte `RuleEngine.evaluate_rules`
benutzt) und schreibt Zeilen in `SimulatedAction`. Es importiert weder
`automation.gateway` noch `automation.safety` noch ein `drivers`-Paket; ein Test in
`tests/test_simulation.py` prüft das am Quelltext. Die Simulation darf deshalb auch
laufen, wenn die Anlage auf „nur beobachten" steht — sie kann per Bauart nichts
schalten.

## Warum jeder Lauf mit Vorlauf rechnet

Ein Regler hat Gedächtnis: der Integralanteil eines PID baut sich über Minuten auf.
Würde ein Lauf nur die seit dem letzten Mal neu eingetroffenen Messwerte durchrechnen,
finge der Integrator jedes Mal bei null an — die Simulation zeigte dann Sprünge, die die
echte Automatik nie machen würde, und wäre als Vergleich wertlos.

Statt den Reglerzustand zwischen den Läufen zu **speichern** (eine weitere Tabelle, die
mit dem Regelsatz veralten kann, sobald sich eine Phase oder eine Einstellung ändert),
rechnet jeder Lauf ein Stück Vergangenheit mit: `WARMUP` vor dem eigentlichen Beginn.
Aufgezeichnet wird nur, was **danach** liegt. Das ist die billigere Hälfte des Tauschs —
ein paar hundert Ticks Rechnung gegen einen persistenten Zustand, den niemand pflegt.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from automation import ai_mode
from automation.backtest import Tick, replay
from automation.lighting import schedule_from
from automation.models import SimulatedAction
from automation.rules import LightState
from core.clock import Clock
from core.logging import get_logger
from devices.models import Device
from devices.roles import devices_for
from grow.models import Grow, GrowPhase, GrowStatus
from grow.phase_templates import merge_night_targets, targets_for_day
from grow.queries import current_phase, phase_day
from sensors.metrics import parse_targets
from sensors.repository import MeasurementRepository

log = get_logger(__name__)

DEFAULT_INTERVAL_S = 300.0
"""Wie oft nachgerechnet wird.

Fünf Minuten, nicht der Zehn-Sekunden-Takt des echten Schedulers: die Simulation muss
nichts rechtzeitig schalten, sie muss nur vollständig sein. Der Preis eines seltenen
Laufs ist allein, dass eine Zeile etwas später in der Timeline erscheint — dafür kostet
sie die Anlage praktisch nichts, und der Vorlauf (siehe `WARMUP`) macht das Ergebnis
unabhängig davon, wann genau gerechnet wurde.
"""

WARMUP = timedelta(hours=2)
"""Wie weit vor dem neuen Abschnitt zusätzlich gerechnet wird, damit der Reglerzustand
eingeschwungen ist — siehe Modul-Docstring. Zwei Stunden sind ein Vielfaches der
Zeitkonstante eines Zeltklimas (~10 min, vgl. `tests/test_pid.py`)."""

BUCKET_S = 60
"""Auflösung der Messwerte. Entspricht `SynthesisConfig.sample_interval_s` — feiner zu
rechnen bringt nichts, weil der PID ohnehin nur einmal je Intervall neu rechnet."""

MAX_WINDOW = timedelta(hours=12)
"""Obergrenze eines einzelnen Laufs.

Stand die Anlage still (oder der Simulationsmodus lief lange nicht), soll der erste Lauf
danach nicht Tage am Stück nachrechnen und dabei die Schleife blockieren. Der Rest wird
nicht nachgeholt: der Modus beantwortet „was täte die Automatik gerade", nicht „was hätte
sie letzte Woche getan" — dafür gibt es den Backtest (WP-474a).
"""


async def _ticks(
    session: AsyncSession,
    clock: Clock,
    grow_id: str,
    start: datetime,
    end: datetime,
    phase: GrowPhase,
) -> list[Tick]:
    """Messwerte als Zeitschritte, Temperatur und Feuchte zusammengeführt.

    Ein Zeitschritt entsteht nur, wenn **beide** Grössen bekannt sind: die Regelsynthese
    erzeugt Regeln auf beide, und ein Tick mit halbem Zustand erzeugte eine Entscheidung
    aus einer Lücke. Fehlt ein Wert in einem Bucket, gilt der zuletzt bekannte — dieselbe
    Annahme, die auch der echte Regelkreis trifft (er liest `Sensor.last_value`).
    """
    repository = MeasurementRepository(session, clock)
    werte: dict[str, dict[datetime, float]] = {}
    for sensor_type in ("temperature", "humidity"):
        serie = await repository.series_by_type(
            grow_id=grow_id,
            sensor_type_id=sensor_type,
            start=start,
            end=end,
            bucket_seconds=BUCKET_S,
        )
        werte[sensor_type] = {
            punkt.time: punkt.value for punkt in serie.points if punkt.value is not None
        }

    plan = schedule_from(dict(phase.light_schedule))
    ticks: list[Tick] = []
    letzte: dict[str, float] = {}
    for moment in sorted(set(werte["temperature"]) | set(werte["humidity"])):
        for sensor_type in ("temperature", "humidity"):
            wert = werte[sensor_type].get(moment)
            if wert is not None:
                letzte[sensor_type] = wert
        if len(letzte) < 2:
            continue
        ticks.append(
            Tick(
                at=moment,
                sensors={(key, ""): value for key, value in letzte.items()},
                lights=(
                    None
                    if plan is None
                    else (LightState.ON if plan.output_at(moment) > 0.0 else LightState.OFF)
                ),
            )
        )
    return ticks


async def run_for_grow(session: AsyncSession, grow: Grow, clock: Clock) -> int:
    """Rechnet den noch offenen Abschnitt eines Grows nach. Gibt die Zahl der neuen
    Zeilen zurück. Committet **nicht** — das macht der Aufrufer."""
    now = clock.now()
    phase = await current_phase(session, grow.id)
    if phase is None:
        return 0

    ergebnis = await ai_mode.build(session, grow, now)
    if not ergebnis.rules:
        return 0

    nach_rolle = await devices_for(session, grow.id)
    geraete: list[Device] = [device for liste in nach_rolle.values() for device in liste]
    if not geraete:
        return 0

    # `simulation_ran_until` ist beim Einschalten auf „jetzt" gesetzt worden (siehe
    # `set_enabled`) — deshalb holt der erste Lauf nichts Altes nach.
    ab = grow.simulation_ran_until or now
    ab = max(ab, now - MAX_WINDOW)
    if ab >= now:
        return 0

    ticks = await _ticks(session, clock, grow.id, ab - WARMUP, now, phase)
    if not ticks:
        grow.simulation_ran_until = now
        return 0

    ziele = parse_targets(
        merge_night_targets(
            targets_for_day(dict(phase.targets), dict(phase.ramps), phase_day(phase, now)),
            lights_on=ticks[-1].lights is not LightState.OFF,
        )
    )

    treffer = replay(
        rules=ergebnis.rules,
        devices=geraete,
        ticks=ticks,
        grow_id=grow.id,
        phase_name=phase.name,
        targets=ziele,
    )

    neu = 0
    for aktion in treffer:
        if aktion.at <= ab:
            continue  # Vorlauf: gerechnet, um den Regler einzuschwingen, nicht aufgezeichnet
        session.add(
            SimulatedAction(
                grow_id=grow.id,
                occurred_at=aktion.at,
                device_id=aktion.device_id,
                device_name=aktion.device_name,
                from_output=aktion.from_output,
                output=aktion.output,
                power=aktion.power,
                automation_name=aktion.automation_name,
                reason=aktion.reason,
                created_at=now,
            )
        )
        neu += 1

    grow.simulation_ran_until = now
    return neu


async def set_enabled(grow: Grow, enabled: bool, now: datetime) -> None:
    """Schaltet den Simulationsmodus für einen Grow.

    **Beim Einschalten wird der Stand auf „jetzt" gesetzt** — das ist die Umsetzung von
    „nicht rückwirkend": der erste Lauf beginnt beim nächsten Messwert, nicht bei der
    vorhandenen Historie. Beim Ausschalten bleiben die bisherigen Zeilen stehen; sie sind
    eine Aufzeichnung, kein Zustand.
    """
    grow.simulation_enabled = enabled
    if enabled:
        grow.simulation_ran_until = now


class SimulationScheduler:
    """Rechnet regelmässig für jeden Grow mit eingeschaltetem Simulationsmodus nach.

    Aufbau wie `media.canopy_scheduler.CanopyScheduler`: `start`/`stop`/`_loop`/`run_once`,
    Fehler eines Grows beenden weder den Lauf noch die Schleife.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        interval_s: float = DEFAULT_INTERVAL_S,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._interval_s = interval_s
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="simulation-scheduler")
        log.info("Simulations-Scheduler gestartet", extra={"interval_s": self._interval_s})

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_s)
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.exception("Simulationslauf fehlgeschlagen", extra={"error": str(error)})

    async def run_once(self) -> int:
        """Ein Durchlauf über alle eingeschalteten Grows. Gibt die Zahl neuer Zeilen zurück."""
        async with self._sessions() as session:
            grow_ids = list(
                (
                    await session.scalars(
                        select(Grow.id).where(
                            Grow.status == GrowStatus.ACTIVE,
                            Grow.simulation_enabled.is_(True),
                        )
                    )
                ).all()
            )

        neu = 0
        for grow_id in grow_ids:
            # Eigene Session je Grow: ein Fehler soll die Aufzeichnung der anderen nicht
            # mit zurückrollen (dieselbe Aufteilung wie `AutomationScheduler.run_once`).
            try:
                async with self._sessions() as session:
                    grow = await session.get(Grow, grow_id)
                    if grow is None:
                        continue
                    neu += await run_for_grow(session, grow, self._clock)
                    await session.commit()
            except Exception as error:
                log.exception(
                    "Simulationslauf für Grow fehlgeschlagen",
                    extra={"grow": grow_id, "error": str(error)},
                )
        return neu


__all__ = ["SimulationScheduler", "run_for_grow", "set_enabled"]
