"""Device Manager (Spec §10, §36).

Hält für jedes aktive Gerät eine Treiberinstanz, den letzten bekannten Zustand und den
letzten Health-Befund. Damit müssen Rule Engine, API und Dashboard nicht bei jedem
Zugriff einen Treiber aufbauen oder ein Gerät befragen.

**Der Manager schaltet nichts.** Er liest, hält vor und persistiert. Der einzige
Schreibpfad zur Hardware ist das Actuation Gateway hinter der Safety Policy Engine
(ADR-0004) — das kommt mit WP-012 und benutzt `record_state()`, um das Ergebnis
festzuhalten.

Beim Laden gilt der **Treiber** als Quelle des Zustands, nicht die Datenbank: ein
MQTT-Node liefert seinen Zustand aus dem Retained-Topic, und das ist nach einem
Neustart des Hubs die Wahrheit — die Datenbank kennt nur, was der Hub zuletzt gesehen
hat. Ein Treiber ohne Gedächtnis (etwa der Simulationstreiber) bekommt seinen
Startzustand über die `driver_config`.

Zur Persistenz: `device_state` hält den aktuellen Zustand, `device_output` den Verlauf.
Der Verlauf ist nötig, weil Charts Geräteausgänge über die Messwerte legen (§24) und
die Energierechnung Leistung über Zeit braucht (§39). Die Energie je Punkt wird beim
Schreiben berechnet, damit eine Tagessumme eine einfache Aggregation bleibt.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.clock import Clock
from core.errors import ConfigurationError, DriverError, NotFoundError
from core.events import EventBus
from core.logging import get_logger
from devices.driver import DeviceDriver
from devices.events import DeviceHealthChanged, DeviceStateChanged
from devices.models import Device, DeviceHealthStatus, DeviceOutput, DeviceRole
from devices.models import DeviceState as DeviceStateRow
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

log = get_logger(__name__)

DriverBuilder = Callable[[str, str, dict[str, object]], DeviceDriver]
"""(driver_type, device_id, config) -> Treiber. Wird von aussen gegeben, damit der
Manager nichts über MQTT-Clients oder andere Abhängigkeiten wissen muss."""

OUTPUT_SAMPLE_INTERVAL_S = 300.0
"""Abstand, in dem auch ohne Änderung ein Punkt in die Geräte-Zeitreihe geschrieben
wird.

Nur bei Änderung zu schreiben wäre sparsamer, aber eine Lampe, die zwölf Stunden
konstant läuft, erzeugte dann keinen einzigen Punkt — ein Tagesdiagramm hätte ein
Loch, und die Energie eines Tages würde dem falschen Tag zugeschlagen (Spec §24, §39).
"""


@dataclass(slots=True)
class _OutputMark:
    """Letzter geschriebener Punkt der Geräte-Zeitreihe.

    `power_w` ist die Leistung, die **seit** diesem Zeitpunkt anlag — nicht die neue.
    Die Energie eines Intervalls muss mit der Leistung gerechnet werden, die während
    des Intervalls floss.

    `estimated` gehört dazu: ob diese Leistung gemessen oder aus der Nennleistung
    geschätzt war. Die Energie erbt die Herkunft der Leistung, aus der sie gerechnet
    wird — sonst wäre die Angabe im nächsten Punkt geraten (WP-029a, Spec §39).
    """

    at: datetime
    power_w: float | None
    estimated: bool = False
    on: bool = False
    """Ob das Gerät seit diesem Zeitpunkt lief — für die Betriebsdauer des Intervalls."""
    last_on_power_w: float | None = None
    """Die zuletzt **gemessene** Leistung, während das Gerät lief (WP-446). Meldet ein Gerät
    nach dem Einschalten eine Weile keine Leistung (Shelly), zählt das Intervall sonst
    als 0 kWh — mit diesem Wert wird es als Schätzung gerechnet statt verschwiegen."""


@dataclass(slots=True)
class DeviceSnapshot:
    """Was der Manager über ein Gerät vorhält."""

    device_id: str
    name: str
    type: str
    driver_type: str
    grow_id: str | None
    zone_id: str | None
    enabled: bool
    state: DeviceState
    capabilities: DeviceCapabilities
    health: DeviceHealth
    min_output: float
    max_output: float
    role: DeviceRole | None = None
    changed_at: datetime | None = None
    driver_error: str | None = None
    """Warum kein Treiber gebaut werden konnte. Ein Gerät mit fehlerhafter
    Konfiguration verschwindet nicht — es ist sichtbar und begründet unbenutzbar."""

    @property
    def usable(self) -> bool:
        return self.enabled and self.driver_error is None and self.health.is_usable

    def effective_limits(self) -> tuple[float, float]:
        """Das jeweils engere Paar aus Gerätegrenzen und Treiber-Capabilities.

        Die konfigurierten Grenzen (Spec §10) und die technischen des Geräts (§9)
        können auseinanderliegen. Für die Regelung gilt der Schnitt — und die
        Safety Policy (§34) legt darauf noch ihre eigenen Grenzen.
        """
        return (
            max(self.min_output, self.capabilities.min_output),
            min(self.max_output, self.capabilities.max_output),
        )


def _state_from_row(row: DeviceStateRow) -> DeviceState:
    """Liest den gespeicherten Zustand.

    Eine gerade angelegte Zeile hat ihre Server-Vorgaben noch nicht — die Spalten sind
    dann `None`. Ein ausgeschaltetes Gerät ist die richtige Annahme: der Hub soll
    nach einem Neustart nichts als eingeschaltet betrachten, was er nicht kennt.
    """
    power = bool(row.power) if row.power is not None else False
    output = float(row.output) if row.output is not None else 0.0
    return DeviceState(
        power=power,
        output=output if power else 0.0,
        power_w=row.power_w,
    )


@dataclass(frozen=True)
class StagedState:
    """Ein in die Transaktion des Aufrufers geschriebener, noch nicht committeter Zustand."""

    device_id: str
    state: DeviceState
    source: str
    before: DeviceState | None
    changed: bool
    counts_as_switch: bool


class DeviceManager:
    """Verwaltet Treiberinstanzen, Zustands-Cache und Health-Befunde."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        events: EventBus,
        build_driver: DriverBuilder,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._events = events
        self._build_driver = build_driver
        self._drivers: dict[str, DeviceDriver] = {}
        self._snapshots: dict[str, DeviceSnapshot] = {}
        self._last_output: dict[str, _OutputMark] = {}
        self._lock = asyncio.Lock()

    # ── Laden ──────────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Baut Treiber für alle Geräte und liest ihren Zustand."""
        async with self._sessions() as session:
            devices = (await session.scalars(select(Device))).all()
            for device in devices:
                await self._load(device, session)
            await session.commit()
        log.info(
            "Geraete geladen",
            extra={
                "devices": len(self._snapshots),
                "with_driver": len(self._drivers),
            },
        )

    async def stop(self) -> None:
        for driver in self._drivers.values():
            await driver.disconnect()
        self._drivers.clear()

    async def ensure_loaded(self) -> int:
        """Lädt Geräte nach, die seit dem Start dazugekommen sind.

        Nötig, weil die Datenbank nicht nur über diesen Prozess beschrieben wird: ein
        Import, ein zweiter Hub-Prozess oder ein direkter Eingriff können Geräte
        anlegen. Ohne dieses Nachladen würde die Rule Engine ein vorhandenes Gerät
        als "unbekannt" melden — ein Fehler, der schwer zu finden ist, weil in der
        Datenbank alles richtig steht.

        Rückgabe: Anzahl der neu geladenen Geräte.
        """
        async with self._sessions() as session:
            known = set(self._snapshots)
            missing = (
                await session.scalars(select(Device).where(Device.id.notin_(known)))
                if known
                else await session.scalars(select(Device))
            )
            loaded = 0
            for device in missing.all():
                await self._load(device, session)
                loaded += 1
            if loaded:
                await session.commit()
        if loaded:
            log.info("Geraete nachgeladen", extra={"count": loaded})
        return loaded

    async def reload(self, device_id: str) -> DeviceSnapshot:
        """Baut den Treiber eines Geräts neu auf.

        Nötig nach jeder Änderung an `driver_type` oder `driver_config` — sonst
        arbeitet der Hub mit der alten Konfiguration weiter, ohne dass es auffällt.
        """
        old = self._drivers.pop(device_id, None)
        if old is not None:
            await old.disconnect()
        async with self._sessions() as session:
            device = await session.get(Device, device_id)
            if device is None:
                self._snapshots.pop(device_id, None)
                raise NotFoundError(f"Gerät '{device_id}' unbekannt")
            snapshot = await self._load(device, session)
            await session.commit()
        return snapshot

    async def forget(self, device_id: str) -> None:
        driver = self._drivers.pop(device_id, None)
        if driver is not None:
            await driver.disconnect()
        self._snapshots.pop(device_id, None)
        self._last_output.pop(device_id, None)

    async def _load(self, device: Device, session: AsyncSession) -> DeviceSnapshot:
        """Baut Treiber und Snapshot für ein Gerät.

        Ein Treiberfehler wird im Snapshot vermerkt, nicht geworfen: ein falsch
        konfiguriertes Gerät darf den Start des Hubs nicht verhindern (Spec §60).
        """
        stored = device.state or DeviceStateRow(device_id=device.id)
        if device.state is None:
            session.add(stored)

        state = _state_from_row(stored)
        capabilities = DeviceCapabilities()
        health = DeviceHealth(status=HealthStatus.OK)
        driver_error: str | None = None

        if device.enabled:
            try:
                driver = self._build_driver(
                    device.driver_type, device.id, dict(device.driver_config)
                )
                await driver.connect()
                capabilities = driver.capabilities()
                state = await driver.get_state()
                health = await driver.health_check()
                self._drivers[device.id] = driver
            except (ConfigurationError, DriverError) as error:
                driver_error = error.message
                health = DeviceHealth(
                    status=HealthStatus.UNREACHABLE,
                    detail=error.message,
                    checked_at=self._clock.now(),
                )
            except Exception as error:
                driver_error = f"{type(error).__name__}: {error}"
                health = DeviceHealth(
                    status=HealthStatus.FAILED,
                    detail=driver_error,
                    checked_at=self._clock.now(),
                )
                log.exception(
                    "Treiber konnte nicht geladen werden",
                    extra={"device": device.id, "error": driver_error},
                )
        else:
            health = DeviceHealth(status=HealthStatus.OK, detail="abgeschaltet")

        snapshot = DeviceSnapshot(
            device_id=device.id,
            name=device.name,
            type=device.type,
            role=device.role,
            driver_type=device.driver_type,
            grow_id=device.grow_id,
            zone_id=device.zone_id,
            enabled=device.enabled,
            state=state,
            capabilities=capabilities,
            health=health,
            min_output=device.min_output,
            max_output=device.max_output,
            changed_at=stored.changed_at,
            driver_error=driver_error,
        )
        self._snapshots[device.id] = snapshot
        self._persist(stored, state, health, source=stored.source or "system")
        return snapshot

    # ── Zugriff ────────────────────────────────────────────────────────────────

    def snapshot(self, device_id: str) -> DeviceSnapshot:
        snapshot = self._snapshots.get(device_id)
        if snapshot is None:
            raise NotFoundError(f"Gerät '{device_id}' ist nicht geladen")
        return snapshot

    def snapshots(self, grow_id: str | None = None) -> list[DeviceSnapshot]:
        """Alle vorgehaltenen Geräte, auf Wunsch nur die eines Grows.

        Die Filterung gehört hierher und nicht in den Aufrufer: ein Dashboard, das
        die Geräte eines anderen Grows zeigt, ist schlimmer als eines ohne Geräte.
        """
        items = [self._snapshots[key] for key in sorted(self._snapshots)]
        if grow_id is None:
            return items
        return [item for item in items if item.grow_id == grow_id]

    def driver(self, device_id: str) -> DeviceDriver:
        """Treiber eines Geräts.

        Nur für das Actuation Gateway (ADR-0004) und für Health-Prüfungen. Wer hier
        `set_state` aufruft, umgeht die Safety Policy.
        """
        driver = self._drivers.get(device_id)
        if driver is None:
            snapshot = self._snapshots.get(device_id)
            reason = snapshot.driver_error if snapshot else "unbekannt"
            raise DriverError(
                f"Kein Treiber fuer '{device_id}'", device_id=device_id, reason=reason
            )
        return driver

    def has_driver(self, device_id: str) -> bool:
        return device_id in self._drivers

    # ── Aktualisieren ──────────────────────────────────────────────────────────

    async def refresh_state(self, device_id: str) -> DeviceState:
        """Liest den Zustand vom Gerät und hält ihn fest."""
        driver = self.driver(device_id)
        state = await driver.get_state()
        await self.record_state(device_id, state, source="poll")
        return state

    async def record_state(
        self, device_id: str, state: DeviceState, source: str = "system"
    ) -> None:
        """Hält einen Zustand fest: Cache, `device_state` und `device_output`.

        Wird vom Zustands-Polling aufgerufen. Das Actuation Gateway benutzt stattdessen
        `stage_state()` in **seiner** Transaktion (WP-507). Bei unveränderten Werten wird
        kein Ereignis erzeugt — sonst wäre das Audit Log voll mit Nicht-Änderungen.
        """
        async with self._lock:
            async with self._sessions() as session:
                staged = await self._stage_locked(session, device_id, state, source)
                await session.commit()
            self._apply_staged_locked(staged)
        await self._publish_staged(staged)

    async def stage_state(
        self, session: AsyncSession, device_id: str, state: DeviceState, source: str
    ) -> StagedState:
        """Schreibt `device_state`/`device_output` in die Transaktion des Aufrufers.

        Kein Commit, kein Cache-Update, kein Ereignis: das passiert erst in
        `finish_staged()`, **nachdem** der Aufrufer committet hat. Scheitert der Commit,
        bleibt der Cache unverändert und es geht kein Ereignis raus (WP-507).
        """
        async with self._lock:
            return await self._stage_locked(session, device_id, state, source)

    async def finish_staged(self, staged: StagedState) -> None:
        """Übernimmt einen committeten `stage_state()` in Cache und Ereignisstrom."""
        async with self._lock:
            self._apply_staged_locked(staged)
        await self._publish_staged(staged)

    async def _stage_locked(
        self, session: AsyncSession, device_id: str, state: DeviceState, source: str
    ) -> StagedState:
        snapshot = self._snapshots.get(device_id)
        before = snapshot.state if snapshot else None
        changed = before is None or (before.power != state.power or before.output != state.output)
        # **Nur ein eigener Schaltbefehl startet die Schaltsperre** (WP-460). Was die
        # Abfrage am Geraet findet, hat das System nicht geschaltet: nach einem Neustart
        # oder einer Wiederverbindung beginnt der Snapshot bei "aus", und der erste
        # gelesene Zustand "an" galt als Schaltvorgang. Am 2026-09-20 sperrte das den
        # Befeuchter 600 s lang gegen jedes Ausschalten, waehrend die Feuchte bei 84 %
        # lag — die Automatik versuchte es alle 10 s und wurde jedes Mal abgelehnt.
        counts_as_switch = source != "poll"

        device = await session.get(Device, device_id)
        if device is None:
            raise NotFoundError(f"Gerät '{device_id}' unbekannt")
        stored = device.state or DeviceStateRow(device_id=device_id)
        if device.state is None:
            session.add(stored)
        self._persist(
            stored,
            state,
            snapshot.health if snapshot else DeviceHealth(),
            source=source,
            changed=changed and counts_as_switch,
        )
        await self._write_output_point(session, device, state, changed)
        return StagedState(
            device_id=device_id,
            state=state,
            source=source,
            before=before,
            changed=changed,
            counts_as_switch=counts_as_switch,
        )

    def _apply_staged_locked(self, staged: StagedState) -> None:
        snapshot = self._snapshots.get(staged.device_id)
        if snapshot is not None:
            snapshot.state = staged.state
            if staged.changed and staged.counts_as_switch:
                snapshot.changed_at = self._clock.now()

    async def _publish_staged(self, staged: StagedState) -> None:
        if staged.changed:
            await self._events.publish(
                DeviceStateChanged(
                    occurred_at=self._clock.now(),
                    device_id=staged.device_id,
                    before=staged.before,
                    after=staged.state,
                    source=staged.source,
                )
            )

    def _persist(
        self,
        stored: DeviceStateRow,
        state: DeviceState,
        health: DeviceHealth,
        source: str,
        changed: bool = False,
    ) -> None:
        stored.power = state.power
        stored.output = state.output
        stored.power_w = state.power_w
        stored.last_seen_at = self._clock.now()
        stored.source = source
        stored.health = DeviceHealthStatus(health.status.value)
        stored.health_detail = health.detail
        if changed:
            stored.changed_at = self._clock.now()

    async def _write_output_point(
        self,
        session: AsyncSession,
        device: Device,
        state: DeviceState,
        changed: bool,
    ) -> None:
        """Schreibt einen Punkt in die Geräte-Zeitreihe.

        Geschrieben wird bei jeder Änderung und sonst im Abstand von
        `OUTPUT_SAMPLE_INTERVAL_S` — siehe die Begründung dort.

        Die Energie des abgelaufenen Intervalls wird mit der Leistung gerechnet, die
        **während** des Intervalls floss, nicht mit der neuen. Fehlt eine Messung,
        wird sie aus der Nennleistung geschätzt: linear, physikalisch ungenau, aber
        besser als eine Lücke in der Energieabrechnung (Spec §39).
        """
        now = self._clock.now()
        previous = self._last_output.get(device.id)
        if previous is None:
            # **Nach einem Neustart** kennt der Manager keinen vorigen Punkt — das erste Intervall
            # ginge sonst verloren (WP-446, drei Deploys am selben Abend = drei Lücken).
            previous = await self._seed_mark(session, device)

        if (
            not changed
            and previous is not None
            and (now - previous.at).total_seconds() < OUTPUT_SAMPLE_INTERVAL_S
        ):
            return

        power_w = state.power_w
        estimated = False
        if power_w is None and device.rated_power_w is not None:
            power_w = device.rated_power_w * state.output / 100.0 if state.power else 0.0
            estimated = True

        energy_wh: float | None = None
        energy_estimated = False
        on_seconds: float | None = None
        if previous is not None:
            seconds = (now - previous.at).total_seconds()
            # Über einer Stunde ist die Annahme "konstanter Zustand" nicht mehr
            # tragfähig — dann lieber keine Zahl als eine erfundene.
            if 0 < seconds <= 3600:
                # Betriebsdauer: der vorige Punkt sagt, ob das Gerät lief. Nicht aus der
                # Zahl der Stichproben rechnen — geschrieben wird auch bei jeder
                # Änderung, und das ergibt zu viele Punkte (WP-029a).
                on_seconds = seconds if previous.on else 0.0
                flowed_w = previous.power_w
                flowed_estimated = previous.estimated
                if flowed_w is None and not previous.on:
                    flowed_w, flowed_estimated = 0.0, False  # aus heisst 0 W, keine Lücke
                elif flowed_w is None and previous.last_on_power_w is not None:
                    # Läuft, aber keine Leistung gemeldet: zuletzt gemessenen Wert fortschreiben.
                    flowed_w, flowed_estimated = previous.last_on_power_w, True
                if flowed_w is not None:
                    energy_wh = flowed_w * seconds / 3600.0
                    # Die Herkunft kommt vom **vorigen** Punkt, denn dessen Leistung floss
                    # im abgelaufenen Intervall (WP-029a, Spec §39).
                    energy_estimated = flowed_estimated

        # Upsert: zwei Aufrufe im selben Zeitstempel dürfen nicht am Primärschlüssel
        # scheitern. Der spätere Wert gewinnt.
        statement = pg_insert(DeviceOutput).values(
            time=now,
            device_id=device.id,
            grow_id=device.grow_id,
            power=state.power,
            output=state.output,
            power_w=power_w,
            energy_wh=energy_wh,
            energy_estimated=energy_estimated,
            on_seconds=on_seconds,
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=["time", "device_id"],
                set_={
                    "power": statement.excluded.power,
                    "output": statement.excluded.output,
                    "power_w": statement.excluded.power_w,
                    "energy_wh": statement.excluded.energy_wh,
                    "energy_estimated": statement.excluded.energy_estimated,
                    "on_seconds": statement.excluded.on_seconds,
                },
            )
        )
        measured_on = power_w if state.power and power_w is not None and not estimated else None
        self._last_output[device.id] = _OutputMark(
            at=now,
            power_w=power_w,
            estimated=estimated,
            on=state.power,
            last_on_power_w=measured_on
            if measured_on is not None
            else (previous.last_on_power_w if previous is not None else None),
        )

    async def _seed_mark(self, session: AsyncSession, device: Device) -> _OutputMark | None:
        """Der letzte gespeicherte Punkt des Geräts als Vergleichspunkt (nach einem Neustart)."""
        row = await session.scalar(
            select(DeviceOutput)
            .where(DeviceOutput.device_id == device.id)
            .order_by(DeviceOutput.time.desc())
            .limit(1)
        )
        if row is None:
            return None
        last_on = await session.scalar(
            select(DeviceOutput.power_w)
            .where(
                DeviceOutput.device_id == device.id,
                DeviceOutput.power.is_(True),
                DeviceOutput.power_w.is_not(None),
                DeviceOutput.power_w > 0,
            )
            .order_by(DeviceOutput.time.desc())
            .limit(1)
        )
        estimated = (
            device.rated_power_w is not None
            and row.power_w is not None
            and abs(row.power_w - (device.rated_power_w * row.output / 100.0 if row.power else 0.0))
            < 1e-6
        )
        return _OutputMark(
            at=row.time,
            power_w=row.power_w,
            estimated=estimated,
            on=row.power,
            last_on_power_w=last_on,
        )

    # ── Health ─────────────────────────────────────────────────────────────────

    async def check_health(self, device_id: str) -> DeviceHealth:
        """Prüft ein Gerät und meldet eine Änderung als Event (Spec §16, §38)."""
        snapshot = self.snapshot(device_id)
        if not self.has_driver(device_id):
            return snapshot.health

        driver = self.driver(device_id)
        health = await driver.health_check()
        previous = snapshot.health.status
        snapshot.health = health

        if health.status is not previous:
            log.info(
                "Geraetezustand geaendert",
                extra={
                    "device": device_id,
                    "status": health.status.value,
                    "previous": previous.value,
                },
            )
            await self._events.publish(
                DeviceHealthChanged(
                    occurred_at=self._clock.now(),
                    device_id=device_id,
                    status=health.status,
                    previous=previous,
                    detail=health.detail,
                )
            )
        return health

    async def check_all(self) -> dict[str, DeviceHealth]:
        """Prüft alle geladenen Geräte und übernimmt ihren tatsächlichen Zustand.

        Ein Treiber kann Zustandsmeldungen unabhängig von einem Schaltauftrag empfangen
        (etwa wenn jemand eine Shelly am Taster oder in ihrer eigenen Oberfläche
        schaltet). Nur den Health-Befund zu lesen lässt den Manager-Cache und die
        Datenbank dann auf dem alten Schaltzustand stehen — die nächste Hysterese-
        Auswertung entscheidet folglich mit einer falschen Ausgangslage.
        """
        results: dict[str, DeviceHealth] = {}
        for device_id in list(self._snapshots):
            try:
                health = await self.check_health(device_id)
                results[device_id] = health
                if health.is_usable:
                    await self.refresh_state(device_id)
            except Exception as error:  # noqa: BLE001 — eine Prüfung darf die anderen nicht stoppen
                log.warning(
                    "Health-Pruefung fehlgeschlagen",
                    extra={"device": device_id, "error": str(error)},
                )
        return results

    def summary(self) -> dict[str, int]:
        """Kurzübersicht für `/health`."""
        snapshots = self._snapshots.values()
        return {
            "total": len(self._snapshots),
            "enabled": sum(1 for item in snapshots if item.enabled),
            "usable": sum(1 for item in snapshots if item.usable),
            "failed": sum(1 for item in snapshots if item.driver_error is not None),
        }
