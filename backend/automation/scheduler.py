"""Automations-Scheduler (Spec §17, §18).

Lässt die Rule Engine periodisch laufen und schickt ihre Vorschläge durch das
Actuation Gateway. Damit ist der Kreis geschlossen:

```
Messwerte → Kennzahlen → Regeln → Safety Policy → Treiber → Audit
```

Drei Eigenschaften, auf die man sich verlassen muss:

* **Ein Fehler beendet die Schleife nicht.** Fällt die Ausfallerkennung still aus, ist
  das schlimmer als eine Fehlermeldung — man merkt es nicht.
* **Ein Grow blockiert die anderen nicht.** Jeder Grow wird für sich abgearbeitet.
* **Der Cooldown wird erst nach der Ausführung gesetzt.** Eine Regel, deren Aktion die
  Safety Policy blockiert hat, soll es beim nächsten Durchlauf wieder versuchen dürfen
  — sonst würde eine einmalige Blockade sie für die Cooldown-Dauer stilllegen.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from automation.engine import UTC_ZONE, ControllerStatus, ProposedAction, RuleEngine, Skip
from automation.events import (
    ControllerTargetReached,
    ControllerTargetUnreachable,
    RuleActionBlocked,
    RuleActionBlockedRecovered,
    RuleEvaluationFailing,
    RuleEvaluationRecovered,
)
from automation.gateway import ActuationGateway
from automation.safety import Actor, ActuationRequest
from core.clock import Clock
from core.events import EventBus
from core.logging import get_logger
from devices.manager import DeviceManager
from grow.models import Grow, GrowStatus
from sensors.metrics import DerivedMetricsEngine, StabilityCache

log = get_logger(__name__)

DEFAULT_INTERVAL_S = 10.0
"""Wie oft die Regeln geprüft werden.

Zehn Sekunden entsprechen dem schnellsten Messintervall aus Spec §14. Häufiger wäre
sinnlos — es gäbe keine neuen Messwerte. Seltener würde einen Feuchtigkeitsanstieg
verschleppen, dessen Trend in %/10 min gerechnet wird.
"""

RULE_EVALUATION_FAILURE_THRESHOLD = 3
"""Ab so vielen **aufeinanderfolgenden** Zyklen mit `Skip.EVALUATION_ERROR` meldet der
Scheduler eine Regel als dauerhaft fehlschlagend (WP-456b, Anlass WP-381: eine Regel
scheiterte 20 Stunden lang an derselben Ausnahme, ohne dass irgendetwas das gemeldet
hätte — nur eine Log-Zeile je Zyklus). Drei Zyklen sind beim Standard-Intervall rund
30 Sekunden: genug, um einen einzelnen, transienten Fehlschlag nicht sofort zu meiden,
aber weit unter „bemerkt es niemand"."""

RULE_BLOCKED_THRESHOLD = 3
"""Ab so vielen **aufeinanderfolgenden** Zyklen, in denen die Safety Policy den
Vorschlag derselben Regel ablehnt (`Verdict.BLOCK`), meldet der Scheduler das (WP-461).
Eigene Konstante statt Wiederverwendung von `RULE_EVALUATION_FAILURE_THRESHOLD`, obwohl
beide denselben Wert haben: die beiden Zustände sind fachlich verschieden (Programmfehler
in der Regel vs. eine gültige Regel, die an einer Grenze scheitert) und sollen unabhängig
voneinander abstimmbar bleiben, falls sich das eine als zu empfindlich erweist."""

CONTROLLER_SATURATION_S = 1800.0
"""Wie lange ein stetiger Regler am Anschlag stehen darf, bevor der Scheduler den
Zielwert als unerreichbar meldet (WP-467).

**Zeit statt Zyklen** — als einzige der drei Schwellen hier. Der Scheduler läuft alle
10 s, der Regler rechnet nach seinem eigenen Sample-Intervall (Vorgabe 60 s); eine
Zyklenzahl hiesse hier also je nach Einstellung etwas völlig anderes. „Seit 30 Minuten"
ist ausserdem das, was in der Meldung steht — eine Zahl, die der Mensch nachvollziehen
kann, ohne die Taktrate des Schedulers zu kennen.

Eine halbe Stunde: Sättigung nach einem Lichtwechsel ist normal und richtig (im Vorfall
aus WP-466 dauerte das Hochfahren rund vier Minuten). Was danach noch am Anschlag steht,
gewinnt dort nichts mehr."""

SWITCHING_ALWAYS_ON_S = 7200.0
"""Dasselbe für ein Ein/Aus-Gerät, das ununterbrochen läuft, ohne seine Ausschaltschwelle
zu erreichen (WP-468).

**Viermal so geduldig wie bei einem stetigen Regler.** Ein Befeuchter in einem trockenen
Raum oder eine Heizung in einer kalten Nacht laufen berechtigt lange am Stück — anders als
ein gesättigter PID ist Dauerlauf hier für sich genommen kein Verdacht, und ein Wächter,
der zu früh ruft, wird weggeklickt. Zwei Stunden ohne das Erreichen der Ausschaltschwelle
heissen dagegen: die Umgebung gibt nicht mehr her (Vorfall WP-466: fünfzehn Stunden)."""


class SaturationTracker:
    """Führt Buch, seit wann ein stetiger Regler ununterbrochen am Anschlag steht
    (WP-467).

    Eigene Klasse und **reine Rechnung** — keine Events, keine Datenbank, keine Uhr:
    `update()` bekommt die Zeit gereicht. Damit ist die Frage „wann wird gemeldet?"
    nachrechenbar, ohne einen Scheduler samt Datenbank aufzubauen; dieselbe Begründung
    wie bei `automation.pid`.

    Zeit statt Zyklen, siehe `CONTROLLER_SATURATION_S`. Regler, die in einem Zyklus
    **nicht** gerechnet haben, fehlen in `controllers` und behalten ihren Stand — sonst
    setzte ein Scheduler, der sechsmal schneller läuft als der Regler, die Uhr dauernd
    zurück.
    """

    def __init__(self, threshold_s: float = CONTROLLER_SATURATION_S) -> None:
        self._threshold_s = threshold_s
        self._since: dict[str, tuple[datetime, bool]] = {}
        """Automation-ID → (seit wann gesättigt, schon gemeldet?)."""

    def update(
        self, now: datetime, controllers: Sequence[ControllerStatus]
    ) -> tuple[list[tuple[ControllerStatus, float]], list[ControllerStatus]]:
        """Einen Zyklus verbuchen.

        Gibt zurück, was zu melden ist: (neu überfällige Regler mit ihrer Dauer in
        Sekunden, wieder erholte). Beides genau einmal je Zustandswechsel — ein
        anhaltender Zustand meldet sich nicht in jedem Zyklus erneut.
        """
        faellig: list[tuple[ControllerStatus, float]] = []
        erholt: list[ControllerStatus] = []

        for status in controllers:
            if status.automation_id is None:
                continue
            if not status.saturated:
                vorher = self._since.pop(status.automation_id, None)
                if vorher is not None and vorher[1]:
                    erholt.append(status)
                continue

            since, reported = self._since.get(status.automation_id, (now, False))
            dauer = (now - since).total_seconds()
            if not reported and dauer >= self._threshold_s:
                faellig.append((status, dauer))
                reported = True
            self._since[status.automation_id] = (since, reported)

        return faellig, erholt


@dataclass(slots=True)
class CycleReport:
    """Was ein Durchlauf bewirkt hat."""

    grow_id: str
    proposed: int = 0
    applied: int = 0
    blocked: int = 0
    clamped: int = 0
    failed: int = 0
    skipped: int = 0
    lines: list[str] = field(default_factory=list)
    """Die Aktionen im Format aus Spec §2 — für Log und Oberfläche."""


class ActionAdapter(Protocol):
    """Optionale höhere Schicht, die Vorschläge anreichert, aber nicht ausführt.

    Die Automation importiert dadurch keine AI-Implementierung. Der Anwendungskontext kann
    den Digital Twin einstecken; der einzige Hardwarepfad bleibt das Gateway darunter.
    """

    async def adapt(
        self,
        session: AsyncSession,
        *,
        grow_id: str,
        actions: Sequence[ProposedAction],
    ) -> list[ProposedAction]: ...


class AutomationScheduler:
    """Führt die Regeln zyklisch aus."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        events: EventBus,
        devices: DeviceManager,
        gateway: ActuationGateway,
        interval_s: float = DEFAULT_INTERVAL_S,
        zone: ZoneInfo = UTC_ZONE,
        action_adapter: ActionAdapter | None = None,
        stability_cache: StabilityCache | None = None,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._events = events
        self._devices = devices
        self._gateway = gateway
        self._interval_s = interval_s
        self._zone = zone
        self._action_adapter = action_adapter
        # **Der Zyklus laeuft alle zehn Sekunden, dauerhaft, auch ohne offenen Browser**
        # — und `compute_now` rechnet den Stability Score ueber 24 Stunden mit. Ohne
        # gemeinsamen Speicher war das der groesste Dauerverbraucher der Anlage (WP-230).
        self._stability_cache = stability_cache
        self._task: asyncio.Task[None] | None = None
        self.last_reports: dict[str, CycleReport] = {}
        self._eval_failure_counts: dict[str, tuple[int, str]] = {}
        """Automation-ID → (aufeinanderfolgende `EVALUATION_ERROR`-Zyklen, Regelname).

        Prozessspeicher, keine Datenbank — wie `AlertEngine._first_seen`: ein Neustart
        des Hubs ist selten, und ein persistenter Zähler würde danach sofort wieder
        alarmieren, obwohl niemand weiss, was in der Zwischenzeit war (WP-456b)."""
        self._gateway_block_counts: dict[str, tuple[int, str]] = {}
        """Wie `_eval_failure_counts`, aber für Vorschläge, die die Safety Policy
        aufeinanderfolgend ablehnt (`Verdict.BLOCK`), statt für Auswertungsfehler
        (WP-461)."""
        self._saturation = SaturationTracker()
        """Buchführung für stetige Regler, die am Anschlag stehen (WP-467)."""
        self._always_on = SaturationTracker(threshold_s=SWITCHING_ALWAYS_ON_S)
        """Dasselbe für Ein/Aus-Geräte im Dauerlauf — eigener Tracker, weil sie einen
        längeren Geduldsfaden bekommen (WP-468, siehe `SWITCHING_ALWAYS_ON_S`)."""

    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="automation-scheduler")
        log.info("Automations-Scheduler gestartet", extra={"interval_s": self._interval_s})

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
                log.exception("Automationslauf fehlgeschlagen", extra={"error": str(error)})

    async def run_once(self) -> list[CycleReport]:
        """Ein Durchlauf über alle aktiven Grows."""
        # **Zuerst der Wächter, und ausserhalb der Grow-Schleife** (WP-079a, Spec §35). Ein
        # Gerät, das über seine Höchstlaufzeit hinaus läuft, muss abgeschaltet werden — auch
        # wenn sein Grow nicht aktiv ist, gar keiner dranhängt oder keine einzige Regel
        # existiert. Sicherheit hängt nicht daran, ob gerade jemand automatisiert.
        #
        # **Ein Fehler hier darf den Automationslauf nicht mitnehmen** und umgekehrt: beide
        # sollen laufen, auch wenn der andere klemmt.
        try:
            await self._gateway.switch_off_overruns()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Laufzeit-Wächter fehlgeschlagen", extra={"error": str(error)})

        # Abgelaufene Befristungen (WP-374a) zurückstellen — vor den Regeln, damit ein
        # freigewordenes Gerät im selben Takt wieder von ihnen geführt wird.
        try:
            await self._gateway.release_expired_holds()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception(
                "Rückstellung von Befristungen fehlgeschlagen", extra={"error": str(error)}
            )

        async with self._sessions() as session:
            grow_ids = list(
                (
                    await session.scalars(select(Grow.id).where(Grow.status == GrowStatus.ACTIVE))
                ).all()
            )

        reports: list[CycleReport] = []
        for grow_id in grow_ids:
            try:
                report = await self.run_for_grow(grow_id)
            except Exception as error:
                log.exception(
                    "Automationslauf für Grow fehlgeschlagen",
                    extra={"grow": grow_id, "error": str(error)},
                )
                continue
            reports.append(report)
            self.last_reports[grow_id] = report
        return reports

    async def run_for_grow(self, grow_id: str) -> CycleReport:
        """Wertet die Regeln eines Grows aus und führt die Vorschläge aus."""
        report = CycleReport(grow_id=grow_id)

        async with self._sessions() as session:
            engine = RuleEngine(
                session=session,
                clock=self._clock,
                devices=self._devices,
                metrics=DerivedMetricsEngine(
                    session=session,
                    clock=self._clock,
                    stability_cache=self._stability_cache,
                ),
                zone=self._zone,
            )
            # `persist_controllers`: ein stetiger Regler muss seinen Integrator und die
            # verstrichene Zeit behalten, sonst kommt er nie über sein Sample-Intervall
            # (Spec §20). Anders als der Cooldown wird das **vor** der Ausführung
            # geschrieben: der Regler hat gerechnet, unabhängig davon, ob die Safety
            # Policy das Ergebnis danach durchlässt.
            evaluation = await engine.evaluate(grow_id, persist_controllers=True)
            proposals = list(evaluation.actions)
            if self._action_adapter is not None:
                proposals = await self._action_adapter.adapt(
                    session, grow_id=grow_id, actions=proposals
                )
            await engine.align_controller_outputs(proposals)
            await session.commit()
            report.proposed = len(evaluation.actions)
            report.skipped = len(evaluation.skipped)

        current_errors = {
            item.automation_id: (item.automation_name, item.detail or "")
            for item in evaluation.skipped
            if item.skip is Skip.EVALUATION_ERROR and item.automation_id is not None
        }
        await self._track_evaluation_failures(grow_id, current_errors)
        await self._track_saturated_controllers(grow_id, evaluation.controllers)

        if not proposals:
            # Keine Regel schlägt gerade etwas vor — also lehnt das Gateway auch nichts
            # ab. Ohne diesen Aufruf bliebe eine zuvor gemeldete dauerhafte Blockade
            # bestehen, obwohl die Regel gar nicht mehr antritt (WP-461).
            await self._track_gateway_blocks(grow_id, {})
            return report

        results = await self._gateway.apply_all([_to_request(action) for action in proposals])

        current_blocks: dict[str, tuple[str, str]] = {}
        executed: list[ProposedAction] = []
        for action, result in zip(proposals, results, strict=False):
            report.lines.append(result.describe())
            if result.error is not None:
                report.failed += 1
                continue
            if not result.decision.allowed:
                report.blocked += 1
                if action.automation_id is not None:
                    current_blocks[action.automation_id] = (
                        action.automation_name,
                        result.decision.describe(),
                    )
                continue
            if result.decision.changed:
                report.clamped += 1
            report.applied += 1
            executed.append(action)
        await self._track_gateway_blocks(grow_id, current_blocks)

        if executed:
            # Cooldown erst jetzt: eine blockierte Regel soll es wieder versuchen dürfen.
            async with self._sessions() as session:
                engine = RuleEngine(
                    session=session,
                    clock=self._clock,
                    devices=self._devices,
                    metrics=DerivedMetricsEngine(
                        session=session,
                        clock=self._clock,
                        stability_cache=self._stability_cache,
                    ),
                )
                await engine.mark_triggered(executed)
                await session.commit()

        if report.applied or report.blocked or report.failed:
            log.info(
                "Automationslauf",
                extra={
                    "grow": grow_id,
                    "applied": report.applied,
                    "blocked": report.blocked,
                    "clamped": report.clamped,
                    "failed": report.failed,
                },
            )
        return report

    async def _track_evaluation_failures(
        self, grow_id: str, current_errors: dict[str, tuple[str, str]]
    ) -> None:
        """Meldet eine Regel, die seit `RULE_EVALUATION_FAILURE_THRESHOLD` Zyklen in
        Folge an derselben Ausnahme scheitert, und meldet ihre Erholung (WP-456b).

        `current_errors` ist Automation-ID → (Regelname, Fehlertext) für **diesen**
        Zyklus. Nur aufeinanderfolgende Fehlschläge zählen: eine Regel, die einmal
        scheitert und im nächsten Zyklus wieder normal auswertet (`Skip.TRIGGER_NOT_MET`,
        ein Vorschlag, oder auch nur eine andere Ausnahme, die von selbst verschwindet),
        beginnt wieder bei null — nur ein **anhaltendes** Scheitern ist der Zustand, den
        WP-381 nicht sichtbar gemacht hat.
        """

        async def failing(automation_id: str, automation_name: str, detail: str) -> None:
            await self._events.publish(
                RuleEvaluationFailing(
                    occurred_at=self._clock.now(),
                    grow_id=grow_id,
                    automation_id=automation_id,
                    automation_name=automation_name,
                    detail=detail,
                )
            )

        async def recovered(automation_id: str, automation_name: str) -> None:
            await self._events.publish(
                RuleEvaluationRecovered(
                    occurred_at=self._clock.now(),
                    grow_id=grow_id,
                    automation_id=automation_id,
                    automation_name=automation_name,
                )
            )

        await self._track_persistent(
            self._eval_failure_counts,
            current_errors,
            RULE_EVALUATION_FAILURE_THRESHOLD,
            failing,
            recovered,
        )

    async def _track_gateway_blocks(
        self, grow_id: str, current_blocks: dict[str, tuple[str, str]]
    ) -> None:
        """Meldet eine Regel, deren Vorschlag seit `RULE_BLOCKED_THRESHOLD` Zyklen in
        Folge von der Safety Policy abgelehnt wird, und meldet ihre Erholung (WP-461).

        `current_blocks` ist Automation-ID → (Regelname, Ablehnungsgrund) für **diesen**
        Zyklus — nur Vorschläge mit `Verdict.BLOCK` (`decision.allowed is False`), nicht
        `CLAMP` (das führt trotzdem aus) oder ein Treiberfehler (den meldet die
        Geräte-Gesundheit, `DeviceHealthChanged`). Anders als bei
        `_track_evaluation_failures` ist die Regel hier fehlerfrei — sie will etwas, das
        die Safety Policy dauerhaft nicht zulässt (Autonomie-Level, Sicherheitsgrenze,
        Mindestschaltzeit gegen eine andere, ständig gegenlaufende Regel).
        """

        async def blocked(automation_id: str, automation_name: str, detail: str) -> None:
            await self._events.publish(
                RuleActionBlocked(
                    occurred_at=self._clock.now(),
                    grow_id=grow_id,
                    automation_id=automation_id,
                    automation_name=automation_name,
                    detail=detail,
                )
            )

        async def recovered(automation_id: str, automation_name: str) -> None:
            await self._events.publish(
                RuleActionBlockedRecovered(
                    occurred_at=self._clock.now(),
                    grow_id=grow_id,
                    automation_id=automation_id,
                    automation_name=automation_name,
                )
            )

        await self._track_persistent(
            self._gateway_block_counts, current_blocks, RULE_BLOCKED_THRESHOLD, blocked, recovered
        )

    async def _track_saturated_controllers(
        self, grow_id: str, controllers: list[ControllerStatus]
    ) -> None:
        """Meldet ein Gerät, das seit langem alles gibt, ohne sein Ziel zu erreichen — und
        seine Erholung (WP-467 für stetige Regler, WP-468 für Ein/Aus-Geräte).

        Zwei Tracker mit verschiedenen Schwellen: ein Ein/Aus-Gerät darf länger am Stück
        laufen als ein PID gesättigt stehen (siehe `SWITCHING_ALWAYS_ON_S`).

        **Nicht über `_track_persistent`**, obwohl es ähnlich aussieht: dort werden
        Zyklen gezählt, hier läuft eine Uhr (Begründung bei `CONTROLLER_SATURATION_S`).
        Die Buchführung selbst steht in `SaturationTracker` — hier bleibt nur das
        Veröffentlichen der Ereignisse.
        """
        now = self._clock.now()
        stetig = [status for status in controllers if not status.switching]
        schaltend = [status for status in controllers if status.switching]

        faellig, erholt = self._saturation.update(now, stetig)
        faellig_schaltend, erholt_schaltend = self._always_on.update(now, schaltend)
        faellig += faellig_schaltend
        erholt += erholt_schaltend

        for status, dauer in faellig:
            await self._events.publish(
                ControllerTargetUnreachable(
                    occurred_at=now,
                    grow_id=grow_id,
                    automation_id=status.automation_id or "",
                    automation_name=status.automation_name,
                    device_id=status.device_id,
                    detail=(
                        f"{status.device_id} läuft seit {dauer / 60:.0f} min "
                        f"ununterbrochen, {status.metric} erreicht die Ausschaltschwelle "
                        f"{status.target:g} nicht (aktuell {status.measurement:g})"
                        if status.switching
                        else f"{status.device_id} seit {dauer / 60:.0f} min auf "
                        f"{status.output:g} %, {status.metric} erreicht das Ziel "
                        f"{status.target:g} nicht (aktuell {status.measurement:g})"
                    ),
                )
            )

        for status in erholt:
            await self._events.publish(
                ControllerTargetReached(
                    occurred_at=now,
                    grow_id=grow_id,
                    automation_id=status.automation_id or "",
                    automation_name=status.automation_name,
                    device_id=status.device_id,
                )
            )

    @staticmethod
    async def _track_persistent(
        counts: dict[str, tuple[int, str]],
        current: dict[str, tuple[str, str]],
        threshold: int,
        on_persisting: Callable[[str, str, str], Awaitable[None]],
        on_recovered: Callable[[str, str], Awaitable[None]],
    ) -> None:
        """Gemeinsame Zähl- und Melde-Logik für einen Zustand, der erst nach mehreren
        **aufeinanderfolgenden** Zyklen meldenswert wird (WP-456b, erweitert WP-461).

        `counts` ist der Prozessspeicher des Aufrufers (Automation-ID → (Zähler,
        Regelname)), `current` der für diesen Zyklus festgestellte Zustand
        (Automation-ID → (Regelname, Detail)). Meldet genau einmal, wenn die Schwelle
        erreicht wird, und genau einmal, wenn ein zuvor gemeldeter Zustand nicht mehr
        vorliegt — keine Wiederholung in jedem weiteren Zyklus, wie bei einem Alert.
        """
        for automation_id, (automation_name, detail) in current.items():
            count = counts.get(automation_id, (0, automation_name))[0] + 1
            counts[automation_id] = (count, automation_name)
            if count == threshold:
                await on_persisting(automation_id, automation_name, detail)

        for automation_id in [aid for aid in counts if aid not in current]:
            count, automation_name = counts.pop(automation_id)
            if count >= threshold:
                await on_recovered(automation_id, automation_name)


def _to_request(action: ProposedAction) -> ActuationRequest:
    """Übersetzt einen Regel-Vorschlag in einen Schaltwunsch."""
    return ActuationRequest(
        device_id=action.device_id,
        output=action.output,
        actor=Actor.AUTOMATION,
        actor_id=action.automation_id,
        automation_name=action.automation_name,
        reason=action.reason,
        # **Die Dauer gehört mit.** Ohne sie kann die Safety Policy die geplante
        # Wassermenge nicht rechnen und meldet `max_watering_ml` in jedem Zyklus als
        # ungeprüft — eine Grenze, die gesetzt ist und nicht greift, ist die
        # gefährlichste Sorte. Beim Code-Review gefunden: hier endete die Angabe.
        duration_s=action.duration_s,
        observations={
            **action.inputs,
            "from_output": action.from_output,
            "to_output": action.output,
        },
        reads_measurements=action.reads_measurements,
        # Welche Messgrösse die Regel treibt — bestimmt, ob eine `OutputHold` einer
        # anderen Messgrösse diesen Wunsch mitsperrt (WP-472).
        quantity=action.inputs.get("trigger"),
    )
