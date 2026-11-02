"""Actuation Gateway (ADR-0004, Spec §2, §34, §51, §56).

**Der einzige Codepfad, der Aktoren schaltet.** Jeder Wunsch — von einem Benutzer, der
Rule Engine, der AI oder dem Fail-Safe — läuft hier durch:

```
Wunsch → Safety Policy → Treiber → Zustand festhalten → Audit-Eintrag
```

Zwei Regeln, die den Aufbau erklären:

* **Nichts passiert stillschweigend** (§56). Auch eine blockierte oder begrenzte
  Aktion wird protokolliert. Eine Aktion, die niemand sieht, ist der schlimmste Fall:
  der Benutzer glaubt, seine Regel arbeite.
* **Der Audit-Eintrag entsteht mit der Aktion, nicht danach.** Wäre es ein zweiter
  Schritt, gäbe es Schaltvorgänge ohne Eintrag — genau die, bei denen etwas
  schiefgegangen ist.

Zur Wirkungsmessung (§51): jeder Eintrag bekommt ein Bewertungsfenster. Nach dessen
Ablauf trägt der Wirkungstask die gemessene Änderung nach; der Digital Twin lernt danach
aus demselben Eintrag.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from automation.events import ActionExecuted
from automation.models import ActionOutcome, ActorType, AuditEntry, OutputHold, SubjectType
from automation.safety import (
    Actor,
    ActuationRequest,
    Decision,
    RuntimeOverrun,
    SafetyContext,
    SafetyPolicy,
    Verdict,
)
from core.clock import Clock
from core.errors import DeviceUnavailableError, DriverError, NotFoundError
from core.events import EventBus
from core.logging import get_correlation_id, get_logger
from core.models import JsonDict
from devices.manager import DeviceManager
from devices.models import Device, DeviceOutput
from devices.models import DeviceState as DeviceStateRow
from devices.schemas import DeviceState
from grow.models import Grow
from sensors.models import Measurement

log = get_logger(__name__)

DEFAULT_EFFECT_WINDOW_S = 900
"""Bewertungsfenster für die Wirkungsmessung (Spec §51: „AFTER 15 MIN")."""

HOLD_RELEASE_GIVE_UP_S = 3600.0
"""WP-374a: so lange wird eine abgelaufene Befristung höchstens zurückzustellen versucht."""

DEVICE_ERROR_BACKOFF_S = 45.0
"""WP-351: Wartezeit nach einem gescheiterten Schreibversuch, bevor dasselbe Gerät
erneut angesteuert wird.

Live beobachtet: eine PID-Regel ohne eigenen Cooldown (§20 — Cooldown 0 ist für
stetige Regler Absicht) wiederholte einen an der Cloud gescheiterten Schreibversuch
bei jedem Scheduler-Takt (alle ~10 s), unbegrenzt. Das kollidierte mit manuellen
Änderungen desselben Geräts über die Oberfläche — zwei nahezu gleichzeitige Schreib-
versuche auf denselben AC-Infinity-Port lehnte die Cloud ab, die Automation probierte
es Sekunden später erneut und kollidierte wieder. Diese Wartezeit ist **kein**
Regel-Cooldown (§20 bleibt bei 0 für PID) — sie gilt geräteweit, für jede Regel, und
schützt vor genau dieser Art von Selbstblockade nach einem externen Fehler, nicht vor
zu häufigem Regeln an sich."""


@dataclass(frozen=True, slots=True)
class ActuationResult:
    """Was das Gateway getan hat — und was nicht."""

    device_id: str
    requested: float
    applied: float | None
    decision: Decision
    audit_id: str | None
    error: str | None = None

    @property
    def executed(self) -> bool:
        return self.applied is not None and self.error is None

    def describe(self) -> str:
        """Einzeiler im Format aus Spec §2."""
        if self.error is not None:
            return f"{self.device_id}: Fehler — {self.error}"
        if not self.decision.allowed:
            return f"{self.device_id}: {self.decision.describe()}"
        return f"{self.device_id} → {self.applied:g} % · {self.decision.describe()}"


MAX_PARALLEL_ACTUATIONS = 8
"""Wie viele Geräte gleichzeitig geschaltet werden (Review P1-8).

Acht, und die Zahl kommt vom Verbindungspool: `Settings.database_pool_size` ist
standardmässig zehn, und jede laufende Schalthandlung hält währenddessen eine Verbindung.
Zwei bleiben damit für alles andere übrig — Anfragen der Oberfläche, Telemetrie, die
Alarmprüfung. Ohne Grenze würde ein Fail-Safe über zwanzig Geräte den Pool leeren und die
Anlage genau in dem Moment blind machen, in dem sie es am wenigsten sein darf.
"""


class ActuationGateway:
    """Setzt Schaltwünsche um — nach Prüfung, mit Protokoll."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        events: EventBus,
        devices: DeviceManager,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._events = events
        self._devices = devices
        self._error_backoff_until: dict[str, datetime] = {}

    # ── Hauptpfad ──────────────────────────────────────────────────────────────

    async def apply(self, request: ActuationRequest) -> ActuationResult:
        """Prüft und führt einen Schaltwunsch aus.

        Wirft nicht bei einer Blockade — die ist ein Ergebnis, kein Fehler. Ein
        Treiberfehler wird ebenfalls als Ergebnis zurückgegeben und protokolliert:
        der Aufrufer (etwa der Scheduler) darf daran nicht abbrechen.
        """
        await self._devices.ensure_loaded()
        snapshot = self._devices.snapshot(request.device_id)

        async with self._sessions() as session:
            device = await session.get(Device, request.device_id)
            if device is None:
                raise NotFoundError(f"Gerät '{request.device_id}' unbekannt")

            policy, context = await self._build_context(session, device, snapshot)
            decision = policy.check(request, context)
            if decision.allowed and request.actor is Actor.AUTOMATION:
                decision = await self._respect_hold(session, request, context, decision)

            if decision.unchecked:
                # Eine Grenze, die gesetzt ist, aber nicht geprüft werden konnte, ist
                # keine Grenze. Das gehört ins Log, nicht ins Vergessen.
                log.warning(
                    "Sicherheitsgrenze konnte nicht geprüft werden",
                    extra={
                        "device": request.device_id,
                        "unchecked": ", ".join(decision.unchecked),
                    },
                )

            if not decision.allowed:
                audit_id = await self._record(
                    session, device, request, decision, applied=None, error=None
                )
                await session.commit()
                log.info(
                    "Aktion blockiert",
                    extra={
                        "device": request.device_id,
                        "constraint": decision.constraint,
                        "actor": request.actor.value,
                    },
                )
                blocked = ActuationResult(
                    device_id=request.device_id,
                    requested=request.output,
                    applied=None,
                    decision=decision,
                    audit_id=audit_id,
                )
                await self._announce(device.grow_id, request, decision, blocked)
                return blocked

            applied: float | None = None
            error: str | None = None
            backoff_until = self._error_backoff_until.get(request.device_id)
            if backoff_until is not None and self._clock.now() < backoff_until:
                # WP-351: ein Gerät, das gerade erst einen Schreibfehler hatte, wird
                # nicht sofort wieder angesteuert — siehe DEVICE_ERROR_BACKOFF_S.
                error = (
                    f"Kürzlich fehlgeschlagen, Rückzug bis "
                    f"{backoff_until.isoformat(timespec='seconds')}"
                )
            else:
                try:
                    driver = self._devices.driver(request.device_id)
                    # WP-350, befristete Diagnosezeile (siehe docs/STATUS.md): die
                    # Treiber-Ebene (z. B. drivers/_ac_infinity_client.py) kennt
                    # keinen Automationskontext, nur diese Stelle hat
                    # `request.automation_name`. Ohne das war unklar, welche Quelle
                    # die wiederholten Schreibfehler gegen AC Infinity auslöst.
                    log.info(
                        "Schaltbefehl an Treiber",
                        extra={
                            "device": request.device_id,
                            "output": decision.output,
                            "actor": request.actor.value,
                            "automation_name": request.automation_name,
                        },
                    )
                    reached = await driver.set_state(
                        DeviceState(power=decision.output > 0.0, output=decision.output)
                    )
                    applied = reached.output
                    self._error_backoff_until.pop(request.device_id, None)
                except (DriverError, DeviceUnavailableError) as failure:
                    error = failure.message
                except Exception as failure:
                    error = f"{type(failure).__name__}: {failure}"
                    log.exception(
                        "Treiber beim Schalten fehlgeschlagen",
                        extra={"device": request.device_id, "error": error},
                    )
                if error is not None:
                    self._error_backoff_until[request.device_id] = self._clock.now() + timedelta(
                        seconds=DEVICE_ERROR_BACKOFF_S
                    )

            # WP-507: Zustand und Audit-Eintrag in **einer** Transaktion. Der Treiber hat
            # bereits geschaltet; jetzt gilt ganz oder gar nicht — kein Audit-Eintrag mit
            # veraltetem `device_state` und umgekehrt.
            # Vorher-Wert **vor** dem Staging lesen: `stage_state` überschreibt
            # `device.state` in dieser Session bereits mit dem neuen Ausgang.
            output_before = _before(device)
            staged = None
            if applied is not None:
                staged = await self._devices.stage_state(
                    session,
                    request.device_id,
                    DeviceState(power=applied > 0.0, output=applied),
                    source=request.actor.value,
                )
            audit_id = await self._record(
                session,
                device,
                request,
                decision,
                applied=applied,
                error=error,
                output_before=output_before,
            )
            if applied is not None and error is None:
                await self._track_hold(session, device, request, context)
            await session.commit()

        if staged is not None:
            # Cache und Ereignis erst nach dem Commit: sonst meldet der Cache einen
            # Zustand, den die Datenbank nicht hat.
            await self._devices.finish_staged(staged)

        result = ActuationResult(
            device_id=request.device_id,
            requested=request.output,
            applied=applied,
            decision=decision,
            audit_id=audit_id,
            error=error,
        )

        await self._announce(device.grow_id, request, decision, result)
        return result

    async def preview(
        self, request: ActuationRequest, *, autonomy_level: int | None = None
    ) -> Decision:
        """Wie `apply`, aber ohne zu schalten und ohne Protokoll-Eintrag (WP-494).

        Für das Schattenprotokoll: was die Sicherheitsprüfung entscheiden würde, ohne die
        Anlage anzufassen. `autonomy_level` überschreibt testweise die gespeicherte Stufe des
        Grows — genau das, was „was hätte Stufe 4 getan" braucht, ohne die Stufe wirklich
        umzustellen.
        """
        await self._devices.ensure_loaded()
        snapshot = self._devices.snapshot(request.device_id)

        async with self._sessions() as session:
            device = await session.get(Device, request.device_id)
            if device is None:
                raise NotFoundError(f"Gerät '{request.device_id}' unbekannt")

            policy, context = await self._build_context(session, device, snapshot)
            if autonomy_level is not None:
                context = replace(context, autonomy_level=autonomy_level)
            decision = policy.check(request, context)
            if decision.allowed and request.actor is Actor.AUTOMATION:
                decision = await self._respect_hold(session, request, context, decision)
            return decision

    async def _respect_hold(
        self,
        session: AsyncSession,
        request: ActuationRequest,
        context: SafetyContext,
        decision: Decision,
    ) -> Decision:
        """Regeln schalten kein Gerät, dessen Ausgang gerade befristet reserviert ist.

        Ohne das überschreibt der nächste Regelzyklus eine befristete Aktion sofort wieder
        (WP-374c). Die Blockade ist ein Ergebnis mit Grund, kein stilles Auslassen.

        **Nur für dieselbe Messgrösse (WP-472).** Eine Feuchte-Empfehlung reservierte einmal
        die Abluft für eine Stunde; als kurz danach die Temperatur weit unter ihr Ziel fiel,
        wurde der Temperatur-PID desselben Geräts eine Stunde lang mitgesperrt — mit der
        Feuchte-Entscheidung, die die Reservierung begründete, hatte er nichts zu tun. Ist
        die Messgrösse **einer** der beiden Seiten unbekannt (`None`), gilt weiter die
        vorsichtigere alte Regel und es wird gesperrt — das betrifft vor allem manuelle
        Aktionen ohne Messgrösse, für die „lieber zu vorsichtig" richtig bleibt.
        """
        hold = await session.scalar(
            select(OutputHold).where(OutputHold.device_id == request.device_id)
        )
        if hold is None or hold.until <= self._clock.now():
            return decision
        if (
            hold.quantity is not None
            and request.quantity is not None
            and hold.quantity != request.quantity
        ):
            return decision
        return Decision(
            verdict=Verdict.BLOCK,
            output=context.current_output,
            requested=request.output,
            constraint="output_hold",
            detail=(
                f"Ausgang bis {hold.until.astimezone(UTC):%H:%M} UTC reserviert "
                f"({hold.actor}: {hold.reason})"
            ),
        )

    async def _track_hold(
        self,
        session: AsyncSession,
        device: Device,
        request: ActuationRequest,
        context: SafetyContext,
    ) -> None:
        """Legt die Befristung an, ersetzt oder beendet sie (WP-374a).

        * Mensch oder KI **mit** `duration_s`: der Ausgang ist bis dahin reserviert und wird
          danach zurückgestellt. Eine laufende Befristung behält ihren Rückstellwert.
        * Mensch, KI oder System **ohne** `duration_s`: eine neue, unbefristete Wahl beendet
          die Befristung ohne Rückstellung.
        * Regeln (`Actor.AUTOMATION`) tragen `duration_s` als Laufzeit-Planung (Wassermenge)
          und begründen keine Reservierung.
        """
        if request.actor is Actor.AUTOMATION:
            return
        existing = await session.scalar(
            select(OutputHold).where(OutputHold.device_id == request.device_id)
        )
        if request.duration_s is None:
            if existing is not None:
                await session.delete(existing)
            return
        until = self._clock.now() + timedelta(seconds=request.duration_s)
        if existing is None:
            session.add(
                OutputHold(
                    device_id=request.device_id,
                    grow_id=device.grow_id,
                    until=until,
                    restore_output=context.current_output,
                    actor=request.actor.value,
                    actor_id=request.actor_id,
                    reason=request.reason[:500],
                    quantity=request.quantity,
                )
            )
        else:
            existing.until = until
            existing.actor = request.actor.value
            existing.actor_id = request.actor_id
            existing.reason = request.reason[:500]
            existing.quantity = request.quantity

    async def release_expired_holds(self) -> list[ActuationResult]:
        """Stellt abgelaufene Befristungen zurück (WP-374a). Läuft im Scheduler-Takt.

        Zurückgestellt wird als `Actor.SYSTEM` mit Begründung und Audit-Eintrag. Gelingt es
        nicht (Treiberfehler, Sperre), bleibt die Zeile und der nächste Takt versucht es
        wieder — bis `HOLD_RELEASE_GIVE_UP_S`, danach wird sie mit Warnung verworfen, damit
        kein Gerät ewig im Rückstellversuch hängt.
        """
        now = self._clock.now()
        async with self._sessions() as session:
            due = [
                (hold.device_id, hold.restore_output, hold.until, hold.reason)
                for hold in (
                    await session.scalars(select(OutputHold).where(OutputHold.until <= now))
                ).all()
            ]
        results: list[ActuationResult] = []
        for device_id, restore, until, reason in due:
            try:
                result = await self.apply(
                    ActuationRequest(
                        device_id=device_id,
                        output=restore,
                        actor=Actor.SYSTEM,
                        reason=f"Befristung abgelaufen, Ausgang zurückgestellt ({reason})",
                    )
                )
            except NotFoundError:
                continue
            results.append(result)
            if result.applied is None and (now - until).total_seconds() > HOLD_RELEASE_GIVE_UP_S:
                log.warning(
                    "Rückstellung einer Befristung aufgegeben",
                    extra={"device": device_id, "error": result.error},
                )
                async with self._sessions() as session:
                    hold = await session.scalar(
                        select(OutputHold).where(OutputHold.device_id == device_id)
                    )
                    if hold is not None:
                        await session.delete(hold)
                        await session.commit()
        return results

    async def _announce(
        self,
        grow_id: str | None,
        request: ActuationRequest,
        decision: Decision,
        result: ActuationResult,
    ) -> None:
        """Meldet die Aktion auf dem Event-Bus (Spec §44).

        **Nach** dem Commit und aus **beiden** Pfaden — dem ausgeführten und dem
        blockierten. Eine blockierte Aktion nicht zu melden wäre derselbe Fehler wie
        sie nicht zu protokollieren: „warum passiert nichts" ist die häufigste Frage
        an eine Automation (§2), und die Blockade ist die Antwort.

        Das Event trägt Kennfelder und die Audit-ID, nicht die Begründung im
        Volltext (ADR-0007).
        """
        await self._events.publish(
            ActionExecuted(
                occurred_at=self._clock.now(),
                grow_id=grow_id,
                device_id=request.device_id,
                outcome=_outcome(decision, result.applied, result.error).value,
                actor=request.actor.value,
                requested=request.output,
                applied=result.applied,
                audit_id=result.audit_id,
                automation_name=request.automation_name,
            )
        )

    async def apply_all(self, requests: list[ActuationRequest]) -> list[ActuationResult]:
        """Führt mehrere Wünsche aus. Ein Fehler stoppt die übrigen nicht.

        **Nebenläufig, mit Grenze** (Review P1-8). Vorher lief das Gerät für Gerät, und
        jedes wartete auf seinen Treiber: `drivers/mqtt.py` gibt der Bestätigung
        standardmässig fünf Sekunden. Acht Geräte an einem nicht erreichbaren Broker waren
        damit vierzig Sekunden — und genau dieser Fall ist der häufigste Auslöser eines
        Fail-Safe (§36). Eine Sicherheitsfunktion, deren Dauer mit der Zahl der Geräte
        wächst und beim wahrscheinlichsten Auslöser am längsten ist, verteilt ihre Kosten
        falsch herum. Jetzt ist die Dauer die des langsamsten Geräts, nicht ihre Summe.

        **Die Reihenfolge der Ergebnisse bleibt die der Wünsche** — `gather` hält sie. Was
        sich ändert, ist die Verschränkung der Datenbankschreibvorgänge, und die ist je
        Gerät ohnehin eine eigene Transaktion.

        Ein unbekanntes Gerät fällt aus der Liste, wie vorher: der Wunsch wird gemeldet und
        übersprungen, die übrigen laufen.
        """
        limit = asyncio.Semaphore(MAX_PARALLEL_ACTUATIONS)

        async def one(request: ActuationRequest) -> ActuationResult | None:
            async with limit:
                try:
                    return await self.apply(request)
                except NotFoundError as error:
                    log.warning(
                        "Schaltwunsch für unbekanntes Gerät",
                        extra={"device": request.device_id, "error": error.message},
                    )
                    return None

        done = await asyncio.gather(*(one(request) for request in requests))
        return [result for result in done if result is not None]

    # ── Fail-Safe (Spec §36) ───────────────────────────────────────────────────

    async def switch_off_overruns(self) -> list[ActuationResult]:
        """Schaltet ab, was länger läuft, als es darf (Spec §35, WP-079a).

        **Der Teil, der vorher fehlte.** Die Höchstlaufzeit wurde nur geprüft, wenn *jemand
        etwas wollte*. Wer eine Pumpe einschaltet und danach nichts mehr fragt — eine Regel,
        die klemmt, ein Handgriff in der Oberfläche, ein abgebrochener Automationslauf —,
        bekam ein Gerät, das unbegrenzt weiterläuft. Genau der Fall, gegen den
        `max_pump_runtime_s` gebaut ist.

        Läuft im Takt des Automations-Schedulers, aber **unabhängig von Grows und Regeln**:
        ein Gerät ohne Grow und ein Grow ohne Automationen sind keine Ausnahme von der
        Sicherheit. Abgeschaltet wird als `Actor.SYSTEM`, mit Begründung und Audit-Eintrag
        (§56) — wer später fragt, warum die Pumpe aus ist, findet die Antwort.
        """
        now = self._clock.now()
        faellig: list[tuple[str, RuntimeOverrun]] = []

        async with self._sessions() as session:
            laufend = (
                await session.scalars(
                    select(Device)
                    .join(DeviceStateRow, DeviceStateRow.device_id == Device.id)
                    .where(DeviceStateRow.power.is_(True), DeviceStateRow.changed_at.is_not(None))
                )
            ).all()
            # Die Grenzen stehen je Grow; ein Gerät ohne Grow kennt nur seine eigene.
            policies: dict[str | None, SafetyPolicy] = {}
            for device in laufend:
                if device.grow_id not in policies:
                    grow = await session.get(Grow, device.grow_id) if device.grow_id else None
                    policies[device.grow_id] = SafetyPolicy.from_json(
                        dict(grow.safety_limits) if grow else {}
                    )
                stored = device.state
                overrun = policies[device.grow_id].runtime_overrun(
                    SafetyContext(
                        now=now,
                        device_type=device.type,
                        device_max_runtime_s=device.max_runtime_s,
                        running_since=stored.changed_at if stored is not None else None,
                    )
                )
                if overrun is not None:
                    faellig.append((device.id, overrun))

        if not faellig:
            return []

        ergebnisse: list[ActuationResult] = []
        for device_id, overrun in faellig:
            log.warning(
                "Höchstlaufzeit erreicht — Gerät wird abgeschaltet",
                extra={
                    "device": device_id,
                    "constraint": overrun.constraint,
                    "running_for_s": round(overrun.running_for),
                    "allowed_s": overrun.allowed_s,
                },
            )
            # **Über `apply`, nicht am Gateway vorbei.** Der Weg schreibt den Audit-Eintrag,
            # meldet das Ereignis und fasst den Treiberfehler ab — ein zweiter, kürzerer Pfad
            # zur Hardware wäre genau das, was die Safety Policy verhindern soll.
            ergebnisse.append(
                await self.apply(
                    ActuationRequest(
                        device_id=device_id,
                        output=0.0,
                        actor=Actor.SYSTEM,
                        reason=(
                            f"Höchstlaufzeit erreicht: läuft seit "
                            f"{overrun.running_for:.0f} s, erlaubt sind "
                            f"{overrun.allowed_s} s ({overrun.constraint})"
                        ),
                        reads_measurements=False,
                    )
                )
            )
        return ergebnisse

    async def enter_fail_safe(self, grow_id: str, reason: str) -> list[ActuationResult]:
        """Bringt die erreichbaren Geräte in den definierten sicheren Zustand.

        **Grenze dieses Mechanismus, ausdrücklich:** er wirkt nur, solange der Hub
        selbst läuft und die Geräte erreicht. Fällt der Hub aus, hilft nur das lokale
        Fallback-Profil des Nodes (§37, WP-027). Das hier ist der Schutz gegen einen
        Ausfall von Datenbank, Broker oder Automationsengine — nicht gegen einen
        Ausfall des Hubs.
        """
        from automation.safety import fail_safe_outputs

        async with self._sessions() as session:
            grow = await session.get(Grow, grow_id)
            if grow is None:
                raise NotFoundError(f"Grow '{grow_id}' unbekannt")
            policy = SafetyPolicy.from_json(dict(grow.safety_limits))

        targets = fail_safe_outputs(policy.limits)
        if not targets:
            log.warning(
                "Kein Fail-Safe-Zustand konfiguriert",
                extra={"grow": grow_id, "reason": reason},
            )
            return []

        log.warning("Fail-Safe ausgelöst", extra={"grow": grow_id, "reason": reason})
        return await self.apply_all(
            [
                ActuationRequest(
                    device_id=device_id,
                    output=output,
                    actor=Actor.SYSTEM,
                    reason=f"Fail-Safe: {reason}",
                    actor_id="fail-safe",
                )
                for device_id, output in sorted(targets.items())
            ]
        )

    # ── Kontext ────────────────────────────────────────────────────────────────

    async def _build_context(
        self, session: AsyncSession, device: Device, snapshot: Any
    ) -> tuple[SafetyPolicy, SafetyContext]:
        """Sammelt, was die Safety Policy zum Urteilen braucht."""
        now = self._clock.now()
        grow = await session.get(Grow, device.grow_id) if device.grow_id else None
        policy = SafetyPolicy.from_json(dict(grow.safety_limits) if grow else {})

        stored = device.state
        temperature = humidity = None
        newest: datetime | None = None
        if device.grow_id:
            temperature = await self._latest(session, device.grow_id, "temperature")
            humidity = await self._latest(session, device.grow_id, "humidity")
            # **`ORDER BY … LIMIT 1` statt `max()`** (Review P1-5): beides liefert
            # denselben Wert, aber nur das erste ist ein rückwärts gelesener Index-Scan
            # auf `ix_measurement_grow_time`. Mit `max()` und dem Filter auf `quality`
            # las PostgreSQL je Chunk alle Zeilen des Grows — bei einem 104-Tage-Grow im
            # Zehn-Sekunden-Takt Millionen, und das hier läuft bei jeder Schalthandlung.
            newest = await session.scalar(
                select(Measurement.time)
                .where(Measurement.grow_id == device.grow_id, Measurement.quality > 0.0)
                .order_by(Measurement.time.desc())
                .limit(1)
            )

        running_since = None
        if stored is not None and stored.power and stored.changed_at is not None:
            running_since = stored.changed_at

        return policy, SafetyContext(
            now=now,
            autonomy_level=grow.autonomy_level if grow else 0,
            current_output=snapshot.state.output,
            device_type=device.type,
            device_min_output=device.min_output,
            device_max_output=device.max_output,
            device_min_switch_interval_s=device.min_switch_interval_s,
            device_max_runtime_s=device.max_runtime_s,
            last_changed_at=stored.changed_at if stored is not None else None,
            running_since=running_since,
            temperature=temperature,
            humidity=humidity,
            newest_measurement_at=newest,
            watering_today_ml=await self._watering_today(session, device),
            flow_ml_h=_flow_rate(device),
        )

    @staticmethod
    async def _latest(session: AsyncSession, grow_id: str, sensor_type_id: str) -> float | None:
        value = await session.scalar(
            select(Measurement.value)
            .where(
                Measurement.grow_id == grow_id,
                Measurement.sensor_type_id == sensor_type_id,
                Measurement.quality > 0.0,
            )
            .order_by(Measurement.time.desc())
            .limit(1)
        )
        return float(value) if value is not None else None

    async def _watering_today(self, session: AsyncSession, device: Device) -> float:
        """Heute schon ausgebrachte Wassermenge in ml.

        Gerechnet aus der Geräte-Zeitreihe und dem konfigurierten Durchfluss. Ohne
        Durchfluss gibt es keine Menge — die Safety Policy meldet die Grenze dann als
        ungeprüft, statt eine Zahl zu erfinden.
        """
        flow = _flow_rate(device)
        if flow is None:
            return 0.0
        start = self._clock.now().astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        rows = (
            await session.execute(
                select(DeviceOutput.time, DeviceOutput.output)
                .where(DeviceOutput.device_id == device.id, DeviceOutput.time >= start)
                .order_by(DeviceOutput.time)
            )
        ).all()
        total = 0.0
        for index, (moment, output) in enumerate(rows):
            if output <= 0.0:
                continue
            following = rows[index + 1][0] if index + 1 < len(rows) else self._clock.now()
            seconds = max(0.0, (following - moment).total_seconds())
            total += flow * output / 100.0 * seconds / 3600.0
        return total

    # ── Protokoll ──────────────────────────────────────────────────────────────

    async def _record(
        self,
        session: AsyncSession,
        device: Device,
        request: ActuationRequest,
        decision: Decision,
        applied: float | None,
        error: str | None,
        output_before: float | None = None,
    ) -> str:
        """Schreibt den Audit-Eintrag (Spec §2, §56).

        `reason` ist Pflichtfeld im Modell: eine Änderung ohne Grund ist nicht
        erklärbar und damit nicht erlaubt.
        """
        outcome = _outcome(decision, applied, error)
        blocked_reason = None
        if decision.verdict is not Verdict.ALLOW:
            blocked_reason = decision.describe()
        if error is not None:
            blocked_reason = f"{blocked_reason + ' · ' if blocked_reason else ''}{error}"
        if decision.unchecked:
            blocked_reason = (
                f"{blocked_reason + ' · ' if blocked_reason else ''}"
                f"ungeprüft: {', '.join(decision.unchecked)}"
            )

        now = self._clock.now()
        value_after = {"output": applied} if applied is not None else {}

        repeated = await self._same_as_last(
            session,
            request=request,
            outcome=outcome,
            value_after=value_after,
            blocked_reason=blocked_reason,
        )
        if repeated is not None:
            repeated.repeat_count += 1
            repeated.last_repeated_at = now
            await session.flush()
            return repeated.id

        entry = AuditEntry(
            occurred_at=now,
            actor_type=ActorType(request.actor.value),
            actor_id=request.actor_id,
            subject_type=SubjectType.DEVICE,
            subject_id=request.device_id,
            action="set_output",
            grow_id=device.grow_id,
            value_before={
                "output": output_before if output_before is not None else _before(device)
            },
            value_after=value_after,
            outcome=outcome,
            reason=request.reason,
            automation_name=request.automation_name,
            confidence=request.confidence,
            observations=dict(request.observations),
            prediction=dict(request.prediction),
            blocked_reason=blocked_reason,
            correlation_id=get_correlation_id(),
            effect_window_s=DEFAULT_EFFECT_WINDOW_S,
        )
        session.add(entry)
        await session.flush()
        return entry.id

    async def _same_as_last(
        self,
        session: AsyncSession,
        *,
        request: ActuationRequest,
        outcome: ActionOutcome,
        value_after: JsonDict,
        blocked_reason: str | None,
    ) -> AuditEntry | None:
        """Der jeweils neueste Eintrag dieses Geräts, falls er identisch ist (WP-042).

        Vorbild ist `AlertEngine._raise`: ein anhaltender Zustand ist **ein** Eintrag.
        Ein Regelkreis, der 100 % will, wo 85 % erlaubt sind, schreibt sonst in jedem
        Zyklus dieselbe Zeile — gemessen 108 in 20 Minuten.

        Was zur Identität gehört und warum:

        * **Ergebnis, Zielwert, Akteur, Automation und Blockierungsgrund.** Ändert sich
          eines davon, ist es ein anderer Vorgang — insbesondere ein anderer
          Blockierungsgrund, denn dann greift eine andere Grenze.
        * **Nicht die Begründung.** Sie enthält bei Regler und Lichtplan die Uhrzeit
          bzw. den Messwert und ändert sich in jedem Zyklus; sie mitzuprüfen würde
          die Entprellung genau dort ausschalten, wo sie gebraucht wird. Der Eintrag
          behält darum die **erste** Begründung, und `last_repeated_at` sagt, bis wann
          es so weiterging — wie `Alert.raised_at` mit `duration_s`.
        * **Nie ein Fehler.** Bei `FAILED` ist die Wiederholung die Information: ein
          Treiber, der zehnmal nicht antwortet, ist etwas anderes als einer, der einmal
          nicht antwortet.
        """
        if outcome is ActionOutcome.FAILED:
            return None

        newest = await session.scalar(
            select(AuditEntry)
            .where(
                AuditEntry.subject_id == request.device_id,
                AuditEntry.subject_type == SubjectType.DEVICE,
                AuditEntry.action == "set_output",
            )
            .order_by(AuditEntry.occurred_at.desc())
            .limit(1)
        )
        if newest is None:
            return None
        if (
            newest.outcome is outcome
            and newest.value_after == value_after
            and newest.actor_type == ActorType(request.actor.value)
            and newest.actor_id == request.actor_id
            and newest.automation_name == request.automation_name
            and newest.blocked_reason == blocked_reason
        ):
            return newest
        return None


def _before(device: Device) -> float:
    stored = device.state
    if stored is None or stored.output is None:
        return 0.0
    return float(stored.output)


def _outcome(decision: Decision, applied: float | None, error: str | None) -> ActionOutcome:
    if error is not None:
        return ActionOutcome.FAILED
    if decision.verdict is Verdict.BLOCK:
        return ActionOutcome.BLOCKED
    if decision.verdict is Verdict.CLAMP:
        return ActionOutcome.CLAMPED
    return ActionOutcome.APPLIED


def _flow_rate(device: Device) -> float | None:
    """Durchfluss eines Bewässerungsgeräts in ml/h, falls konfiguriert."""
    value = device.driver_config.get("water_ml_h")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None
