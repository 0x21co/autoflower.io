"""Alert Engine (Spec §38).

Prüft zyklisch, ob eine Grenze überschritten ist, und hört auf dem Event-Bus für
Ereignisse, die sofort gelten (Gerät ausgefallen, Sensor stumm, Aktion blockiert).

## Zwei Stufen

| Stufe | Auslöser | Severity |
|-------|----------|----------|
| Zielbereich verlassen | `GrowPhase.targets` (§12) | `WARNING` |
| Sicherheitsgrenze überschritten | `SafetyLimits` (§35) | `CRITICAL` |

Die Stufen brauchen keine eigene Konfiguration: die Zahlen sind ohnehin gesetzt, weil
Regelung und Safety Policy sie brauchen. Eine dritte Zahlenreihe nur für Alarme wäre
eine weitere Stelle, an der etwas auseinanderlaufen kann.

## Mindestdauer

Ein überschrittener Wert wird gemerkt, aber erst nach `min_duration_s` gemeldet. Die
Dauer steht dann in der Meldung — genau wie im Beispiel in §38 („Duration 8 minutes").

Der Zähler liegt im Speicher, nicht in der Datenbank: nach einem Neustart des Hubs
beginnt er neu. Das ist bewusst so — ein Neustart ist selten, und ein persistenter
Zähler würde beim ersten Lauf nach einer Woche Stillstand sofort alarmieren, obwohl
niemand weiss, was in der Zwischenzeit war.
"""

from __future__ import annotations

import asyncio
import enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alerts.channels import Channel, LocalChannel, Notification, WebhookChannel
from alerts.events import AlertRaised, AlertResolved
from alerts.models import NotificationChannel
from alerts.registry import NotifierRegistry
from automation.events import (
    ControllerTargetReached,
    ControllerTargetUnreachable,
    RuleActionBlocked,
    RuleActionBlockedRecovered,
    RuleEvaluationFailing,
    RuleEvaluationRecovered,
)
from automation.models import ActionOutcome, ActorType, Alert, AuditEntry, Severity, SubjectType
from automation.safety import SafetyLimits, SafetyPolicy
from core.backup_events import BackupFailed, BackupRecovered
from core.clock import Clock
from core.events import EventBus
from core.logging import get_logger, redact_text
from core.psychrometrics import humidity_for_air_vpd, vpd
from core.usb_events import UsbStorageLow, UsbStorageRecovered
from devices.events import DeviceHealthChanged
from devices.models import ControlMode, Device, DeviceOutput
from grow.models import Grow, GrowStatus
from grow.queries import active_targets, current_phase
from sensors.metrics import TARGETABLE_METRICS, TargetRange
from sensors.models import DerivedMetric, Sensor, SensorType

log = get_logger(__name__)


class Code(enum.StrEnum):
    """Stabile Bezeichner. Clients reagieren darauf, nicht auf den Meldungstext."""

    TEMPERATURE_HIGH = "temperature_high"
    TEMPERATURE_LOW = "temperature_low"
    HUMIDITY_HIGH = "humidity_high"
    HUMIDITY_LOW = "humidity_low"
    TARGET_OUT_OF_RANGE = "target_out_of_range"
    DEVICE_FAILED = "device_failed"
    SENSOR_STALE = "sensor_stale"
    ACTION_BLOCKED = "action_blocked"
    """Der Vorschlag einer Regel wird seit mehreren Zyklen in Folge von der Safety
    Policy abgelehnt (`Verdict.BLOCK`) — ereignisgetrieben wie `device_failed`, ausgelöst
    vom Scheduler (WP-461). Gesteuert über `AlertSettings.notify_blocked_actions`, die bis
    dahin ohne Wirkung war."""
    DEVICE_CYCLING = "device_cycling"
    """Ein Ein/Aus-Gerät schaltet auffallend oft (Wächter, WP-448)."""
    TARGETS_INCONSISTENT = "targets_inconsistent"
    """Temperatur-, Feuchte- und VPD-Ziel der Phase sind zusammen nicht erreichbar (WP-448)."""
    POWER_DATA_MISSING = "power_data_missing"
    """Für ein Gerät ist keine Leistung bekannt — sein Strom fehlt in der Kostenauswertung."""
    BACKUP_FAILED = "backup_failed"
    """Ein Backup-Lauf ist gescheitert (WP-465) — ereignisgetrieben, ausgelöst vom
    Backup-Zeitplan, aufgelöst beim nächsten gelungenen Backup. Ein-/abschaltbar über
    `Settings.backup_notify` (Oberfläche: Backup → Zeitplan)."""
    USB_STORAGE_LOW = "usb_storage_low"
    """Der geteilte USB-Stick (Backup und/oder Kamerabilder, WP-515) hat wenig freien
    Platz — ereignisgetrieben wie `backup_failed`, ausgelöst von einem periodischen Check
    in `api/main.py::_alert_loop`, aufgelöst beim nächsten Nachsehen mit genug Platz."""
    RULE_EVALUATION_FAILING = "rule_evaluation_failing"
    """Eine Regel scheitert seit mehreren Zyklen in Folge an derselben Ausnahme
    (WP-456b, Anlass WP-381) — ereignisgetrieben wie `device_failed`, nicht
    zyklisch: die zyklische Prüfung sieht keine vergangenen Automationsläufe."""
    TARGET_UNREACHABLE = "target_unreachable"
    """Ein stetiger Regler steht seit einer halben Stunde am Anschlag, ohne sein Ziel zu
    erreichen (WP-467, Anlass WP-466) — die Stellgrösse ist am Ende ihrer Wirkung, nicht
    die Regel fehlerhaft. Ereignisgetrieben, ausgelöst vom Scheduler, abschaltbar über
    `AlertSettings.notify_target_unreachable`.

    **Nicht `TARGETS_INCONSISTENT`.** Dort widersprechen sich die Zielwerte der Phase
    rechnerisch; hier ist jeder Zielwert für sich plausibel, nur das vorhandene Gerät
    schafft ihn nicht."""


CYCLIC_CODES = frozenset(
    {
        Code.TEMPERATURE_HIGH.value,
        Code.TEMPERATURE_LOW.value,
        Code.HUMIDITY_HIGH.value,
        Code.HUMIDITY_LOW.value,
        Code.TARGET_OUT_OF_RANGE.value,
        Code.SENSOR_STALE.value,
        Code.DEVICE_CYCLING.value,
        Code.TARGETS_INCONSISTENT.value,
        Code.POWER_DATA_MISSING.value,
    }
)
"""Codes, die die zyklische Prüfung selbst feststellt — und deshalb auch selbst
auflösen darf.

Ereignisgetriebene Codes (`device_failed`) stehen absichtlich **nicht** darin: die
zyklische Prüfung sieht den Gerätezustand nicht und würde einen berechtigten Alarm
löschen. Die werden aufgelöst, wenn das Gegenereignis kommt.
"""


@dataclass(frozen=True, slots=True)
class Condition:
    """Ein festgestellter Zustand, der einen Alert auslösen kann."""

    code: str
    severity: Severity
    message: str
    grow_id: str | None = None
    subject_type: str | None = None
    subject_id: str | None = None
    value: float | None = None
    limit_value: float | None = None
    min_duration_s: int = 0

    @property
    def key(self) -> tuple[str | None, str, str | None]:
        """Womit derselbe Zustand wiedererkannt wird.

        Enthält das Subjekt: zwei ausgefallene Geräte sind zwei Alerts, aber dasselbe
        Gerät zweimal geprüft ist einer.
        """
        return (self.grow_id, self.code, self.subject_id)


@dataclass(slots=True)
class AlertReport:
    raised: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    """Zustände, die die Mindestdauer noch nicht erreicht haben."""


class AlertEngine:
    """Erzeugt, hält und löst Alerts auf."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        events: EventBus,
        notifiers: NotifierRegistry | None = None,
        timezone: str = "UTC",
    ) -> None:
        self._timezone = timezone
        self._sessions = session_factory
        self._clock = clock
        self._events = events
        # Ein eigenes Register, falls keines gereicht wird: die Engine läuft auch in Tests
        # und im Seed, und ein fehlendes Register wäre dort ein Absturz statt einer
        # fehlenden Zustellung.
        self._notifiers = notifiers or _default_registry()
        self._first_seen: dict[tuple[str | None, str, str | None], datetime] = {}
        self._unsubscribe: list[object] = []

    # ── Ereignisse ─────────────────────────────────────────────────────────────

    def subscribe(self) -> None:
        """Hört auf Ereignisse, die sofort gelten.

        Ein ausgefallenes Gerät oder ein stummer Sensor braucht keine Mindestdauer: das
        Ereignis ist der Zustand, und er ist eindeutig.
        """
        self._unsubscribe.append(
            self._events.subscribe(DeviceHealthChanged, self._on_device_health)
        )
        self._unsubscribe.append(self._events.subscribe(BackupFailed, self._on_backup_failed))
        self._unsubscribe.append(self._events.subscribe(BackupRecovered, self._on_backup_recovered))
        self._unsubscribe.append(self._events.subscribe(UsbStorageLow, self._on_usb_storage_low))
        self._unsubscribe.append(
            self._events.subscribe(UsbStorageRecovered, self._on_usb_storage_recovered)
        )
        self._unsubscribe.append(
            self._events.subscribe(RuleEvaluationFailing, self._on_rule_evaluation_failing)
        )
        self._unsubscribe.append(
            self._events.subscribe(RuleEvaluationRecovered, self._on_rule_evaluation_recovered)
        )
        self._unsubscribe.append(
            self._events.subscribe(RuleActionBlocked, self._on_rule_action_blocked)
        )
        self._unsubscribe.append(
            self._events.subscribe(
                RuleActionBlockedRecovered, self._on_rule_action_blocked_recovered
            )
        )
        self._unsubscribe.append(
            self._events.subscribe(
                ControllerTargetUnreachable, self._on_controller_target_unreachable
            )
        )
        self._unsubscribe.append(
            self._events.subscribe(ControllerTargetReached, self._on_controller_target_reached)
        )

    async def _on_backup_failed(self, event: BackupFailed) -> None:
        """WP-465. Kein Grow: das Backup gehört der Anlage. Zugestellt wird an die Kanäle,
        die für **alle** Grows gelten (Mehr → Benachrichtigungen, ohne Grow-Zuordnung)."""
        await self._raise(
            Condition(
                code=Code.BACKUP_FAILED.value,
                severity=Severity.WARNING,
                message=f"Backup fehlgeschlagen: {event.detail}",
                subject_type="backup",
                subject_id="backup",
            )
        )

    async def _on_backup_recovered(self, event: BackupRecovered) -> None:
        await self._resolve_matching(
            grow_id=None, code=Code.BACKUP_FAILED.value, subject_id="backup"
        )

    async def _on_usb_storage_low(self, event: UsbStorageLow) -> None:
        """WP-515. Kein Grow: der Stick gehört der Anlage, wie das Backup-Ziel."""
        await self._raise(
            Condition(
                code=Code.USB_STORAGE_LOW.value,
                severity=Severity.WARNING,
                message=event.detail,
                subject_type="usb_storage",
                subject_id="usb_storage",
            )
        )

    async def _on_usb_storage_recovered(self, event: UsbStorageRecovered) -> None:
        await self._resolve_matching(
            grow_id=None, code=Code.USB_STORAGE_LOW.value, subject_id="usb_storage"
        )

    async def _on_device_health(self, event: DeviceHealthChanged) -> None:
        if not event.became_unusable:
            await self._resolve_matching(
                grow_id=event.grow_id, code=Code.DEVICE_FAILED.value, subject_id=event.device_id
            )
            return
        detail = event.detail or event.status.value
        await self._raise(
            Condition(
                code=Code.DEVICE_FAILED.value,
                severity=Severity.CRITICAL,
                message=f"Gerät {event.device_id} nicht erreichbar: {detail}",
                grow_id=event.grow_id,
                subject_type="device",
                subject_id=event.device_id,
            )
        )

    async def _on_rule_evaluation_failing(self, event: RuleEvaluationFailing) -> None:
        """WP-456b: eine Regel, die dauerhaft an derselben Ausnahme scheitert, ist für
        den Grow so wirksam wie ein ausgefallenes Gerät — sie regelt nichts mehr, ohne
        dass irgendwo „aus" steht. Severity `critical`, aus demselben Grund."""
        await self._raise(
            Condition(
                code=Code.RULE_EVALUATION_FAILING.value,
                severity=Severity.CRITICAL,
                message=(
                    f"Regel „{event.automation_name}“ scheitert seit mehreren Zyklen an "
                    f"derselben Ausnahme und wertet nicht mehr aus: {event.detail}"
                ),
                grow_id=event.grow_id,
                subject_type="automation",
                subject_id=event.automation_id,
            )
        )

    async def _on_rule_evaluation_recovered(self, event: RuleEvaluationRecovered) -> None:
        await self._resolve_matching(
            grow_id=event.grow_id,
            code=Code.RULE_EVALUATION_FAILING.value,
            subject_id=event.automation_id,
        )

    async def _on_rule_action_blocked(self, event: RuleActionBlocked) -> None:
        """WP-461: anders als eine fehlschlagende Auswertung (`RULE_EVALUATION_FAILING`)
        ist die Regel hier fehlerfrei — sie will nur dauerhaft etwas, das die Safety
        Policy nicht zulässt. `notify_blocked_actions` (bis hierher ohne Wirkung) kann
        das gezielt abschalten, für einen Grow, dessen Regeln absichtlich oft an einer
        Grenze anstehen."""
        async with self._sessions() as session:
            grow = await session.get(Grow, event.grow_id) if event.grow_id else None
            if grow is not None:
                limits = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
                if not limits.alerts.notify_blocked_actions:
                    return
        await self._raise(
            Condition(
                code=Code.ACTION_BLOCKED.value,
                severity=Severity.WARNING,
                message=(
                    f"Regel „{event.automation_name}“ wird seit mehreren Zyklen von der "
                    f"Safety Policy abgelehnt: {event.detail}"
                ),
                grow_id=event.grow_id,
                subject_type="automation",
                subject_id=event.automation_id,
            )
        )

    async def _on_rule_action_blocked_recovered(self, event: RuleActionBlockedRecovered) -> None:
        await self._resolve_matching(
            grow_id=event.grow_id,
            code=Code.ACTION_BLOCKED.value,
            subject_id=event.automation_id,
        )

    async def _on_controller_target_unreachable(self, event: ControllerTargetUnreachable) -> None:
        """WP-467: der Regler darf schalten und schaltet auch — es bewirkt nur nichts
        mehr. Das ist keine Fehlfunktion, sondern eine Nachricht an den Menschen: mit
        diesem Gerät ist der Zielwert nicht zu halten."""
        async with self._sessions() as session:
            grow = await session.get(Grow, event.grow_id) if event.grow_id else None
            if grow is not None:
                limits = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
                if not limits.alerts.notify_target_unreachable:
                    return
        await self._raise(
            Condition(
                code=Code.TARGET_UNREACHABLE.value,
                severity=Severity.WARNING,
                message=(
                    f"Regel „{event.automation_name}“ erreicht ihr Ziel nicht: "
                    f"{event.detail}. Das Gerät ist am Ende seiner Wirkung — "
                    f"weiter aufdrehen bringt nichts."
                ),
                grow_id=event.grow_id,
                subject_type="automation",
                subject_id=event.automation_id,
            )
        )

    async def _on_controller_target_reached(self, event: ControllerTargetReached) -> None:
        await self._resolve_matching(
            grow_id=event.grow_id,
            code=Code.TARGET_UNREACHABLE.value,
            subject_id=event.automation_id,
        )

    # ── Zyklische Prüfung ──────────────────────────────────────────────────────

    async def evaluate(self, grow_id: str) -> AlertReport:
        """Prüft die Grenzen eines Grows."""
        report = AlertReport()
        async with self._sessions() as session:
            grow = await session.get(Grow, grow_id)
            if grow is None:
                return report
            limits = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
            readings = await self._readings(session, grow_id)
            # **Getrennt gehalten, mit Absicht** (WP-201). Berechnete Kennzahlen gehen
            # nur in die Zielbereichspruefung — nicht in die Sicherheitsgrenzen und
            # **nicht** in die Veraltet-Meldung. Ein VPD entsteht aus Temperatur und
            # Feuchte: bleiben die aus, meldete sonst dieselbe Ursache dreimal, und
            # „zwei Meldungen fuer einen Zustand sind eine zu viel" steht zwei
            # Funktionen weiter unten als Regel.
            berechnet = await self._derived_readings(session, grow_id)
            targets = await self._targets(session, grow_id)
            watch = await self._watch_data(session, grow_id, limits)

        conditions = [
            *self._limit_conditions(grow_id, limits, readings),
            *self._target_conditions(grow_id, limits, readings, berechnet, targets),
            *self._stale_conditions(grow_id, limits, readings),
            *self._watch_conditions(grow_id, limits, targets, watch),
        ]

        active_keys = {condition.key for condition in conditions}
        now = self._clock.now()

        for condition in conditions:
            first = self._first_seen.setdefault(condition.key, now)
            elapsed = (now - first).total_seconds()
            if elapsed < condition.min_duration_s:
                report.pending.append(condition.code)
                continue
            alert_id = await self._raise(condition, duration_s=int(elapsed))
            if alert_id is not None:
                report.raised.append(alert_id)

        # Zähler für vorbeigegangene Zustände aufräumen.
        for key in [
            key for key in self._first_seen if key[0] == grow_id and key not in active_keys
        ]:
            del self._first_seen[key]

        # Auflösen anhand der **offenen Alerts in der Datenbank**, nicht anhand des
        # Zählers im Speicher. Sonst bliebe ein Alert, der vor einem Neustart des Hubs
        # entstanden ist, für immer offen — der Zähler kennt ihn nicht mehr.
        report.resolved.extend(await self._resolve_gone(grow_id, active_keys))
        return report

    async def evaluate_all(self) -> dict[str, AlertReport]:
        async with self._sessions() as session:
            grow_ids = list(
                (
                    await session.scalars(select(Grow.id).where(Grow.status == GrowStatus.ACTIVE))
                ).all()
            )
        return {grow_id: await self.evaluate(grow_id) for grow_id in grow_ids}

    # ── Bedingungen ────────────────────────────────────────────────────────────

    def _limit_conditions(
        self, grow_id: str, limits: SafetyLimits, readings: dict[str, tuple[float, datetime]]
    ) -> list[Condition]:
        """Verletzungen der Sicherheitsgrenzen (§35) — kritisch."""
        checks = (
            ("temperature", limits.max_temperature, True, Code.TEMPERATURE_HIGH, "Temperatur"),
            ("temperature", limits.min_temperature, False, Code.TEMPERATURE_LOW, "Temperatur"),
            ("humidity", limits.max_humidity, True, Code.HUMIDITY_HIGH, "Luftfeuchtigkeit"),
            ("humidity", limits.min_humidity, False, Code.HUMIDITY_LOW, "Luftfeuchtigkeit"),
        )
        found: list[Condition] = []
        for quantity, limit, is_maximum, code, label in checks:
            if limit is None or quantity not in readings:
                continue
            value = readings[quantity][0]
            breached = value > limit if is_maximum else value < limit
            if not breached:
                continue
            direction = "über" if is_maximum else "unter"
            found.append(
                Condition(
                    code=code.value,
                    severity=Severity.CRITICAL,
                    message=f"{label} {value:g} {direction} Sicherheitsgrenze {limit:g}",
                    grow_id=grow_id,
                    subject_type="sensor_type",
                    subject_id=quantity,
                    value=value,
                    limit_value=limit,
                    min_duration_s=limits.alerts.critical_min_duration_s,
                )
            )
        return found

    def _target_conditions(
        self,
        grow_id: str,
        limits: SafetyLimits,
        readings: dict[str, tuple[float, datetime]],
        berechnet: dict[str, tuple[float, datetime]],
        targets: dict[str, TargetRange],
    ) -> list[Condition]:
        """Verlassener Zielbereich der Phase (§12) — Warnung.

        Wird unterdrückt, wenn für dieselbe Größe schon eine Sicherheitsgrenze reisst:
        zwei Meldungen für einen Zustand sind eine zu viel.
        """
        critical = {
            condition.subject_id for condition in self._limit_conditions(grow_id, limits, readings)
        }
        # Gemessenes gewinnt bei Namensgleichheit. Sie kann heute nicht vorkommen — die
        # Bezeichner sind disjunkt —, aber die Reihenfolge festzulegen kostet nichts und
        # erspart die Frage, sobald jemand einen Sensortyp „vpd" anlegt.
        messbar = {**berechnet, **readings}
        found: list[Condition] = []
        for quantity, target in targets.items():
            if quantity in critical or quantity not in messbar or not target.defined:
                continue
            value = messbar[quantity][0]
            if target.contains(value):
                continue
            bound = (
                target.maximum
                if target.maximum is not None and value > target.maximum
                else target.minimum
            )
            found.append(
                Condition(
                    code=Code.TARGET_OUT_OF_RANGE.value,
                    severity=Severity.WARNING,
                    message=f"{quantity} {value:g} außerhalb des Zielbereichs der Phase",
                    grow_id=grow_id,
                    subject_type="sensor_type",
                    subject_id=quantity,
                    value=value,
                    limit_value=bound,
                    min_duration_s=limits.alerts.min_duration_s,
                )
            )
        return found

    def _stale_conditions(
        self, grow_id: str, limits: SafetyLimits, readings: dict[str, tuple[float, datetime]]
    ) -> list[Condition]:
        """Sensoren, die nichts mehr liefern (§35).

        Keine Mindestdauer: der Stale-Timeout **ist** die Dauer.
        """
        timeout = limits.sensor_stale_timeout_s
        if timeout is None:
            return []
        now = self._clock.now()
        found: list[Condition] = []
        for quantity, (_, seen_at) in sorted(readings.items()):
            age = (now - seen_at).total_seconds()
            if age <= timeout:
                continue
            found.append(
                Condition(
                    code=Code.SENSOR_STALE.value,
                    severity=Severity.WARNING,
                    message=f"{quantity} liefert seit {age:.0f} s keine Werte",
                    grow_id=grow_id,
                    subject_type="sensor_type",
                    subject_id=quantity,
                    value=age,
                    limit_value=float(timeout),
                )
            )
        return found

    # ── Erzeugen und Auflösen ──────────────────────────────────────────────────

    # ── Wächter (WP-448) ───────────────────────────────────────────────────────
    #
    # Drei Fehlerklassen, die kein Test findet, weil sie in der **Konfiguration** liegen und
    # nicht im Code: ein Gerät, das ständig schaltet (site-001: Luftbefeuchter alle 5 min),
    # Zielbereiche, die einander widersprechen (VPD-Ziel bei diesen Temperatur- und
    # Feuchtegrenzen gar nicht erreichbar), und Geräte ohne bekannte Leistung (ihr Strom
    # fehlt still in der Kostenauswertung). Sie laufen als gewöhnliche Alarme: mit Entprellung,
    # Auflösung, Benachrichtigung.

    async def _watch_data(
        self, session: AsyncSession, grow_id: str, limits: SafetyLimits
    ) -> _WatchData:
        data = _WatchData()
        now = self._clock.now()
        settings = limits.alerts
        devices = list(
            (
                await session.scalars(
                    select(Device).where(Device.grow_id == grow_id, Device.enabled.is_(True))
                )
            ).all()
        )
        if settings.max_switches_per_hour is not None:
            on_off = {d.id: d for d in devices if d.control_mode is ControlMode.ON_OFF}
            if on_off:
                rows = (
                    await session.execute(
                        select(AuditEntry.subject_id, func.count())
                        .where(
                            AuditEntry.grow_id == grow_id,
                            AuditEntry.subject_type == SubjectType.DEVICE,
                            AuditEntry.action == "set_output",
                            AuditEntry.outcome == ActionOutcome.APPLIED,
                            AuditEntry.actor_type == ActorType.AUTOMATION,
                            AuditEntry.subject_id.in_(list(on_off)),
                            AuditEntry.occurred_at > now - timedelta(hours=1),
                        )
                        .group_by(AuditEntry.subject_id)
                    )
                ).all()
                data.switches = {
                    device_id: (count, on_off[device_id])
                    for device_id, count in rows
                    if device_id in on_off
                }
        if settings.check_power_data:
            since = now - timedelta(hours=24)
            with_power = set(
                (
                    await session.scalars(
                        select(DeviceOutput.device_id)
                        .where(
                            DeviceOutput.grow_id == grow_id,
                            DeviceOutput.time > since,
                            DeviceOutput.power_w.is_not(None),
                        )
                        .distinct()
                    )
                ).all()
            )
            # Erst nach einem Tag Betrieb: ein frisch angelegtes Gerät hat noch keine Punkte.
            data.without_power = [
                device
                for device in devices
                if device.rated_power_w is None
                and device.id not in with_power
                and device.created_at is not None
                and now - device.created_at > timedelta(hours=24)
            ]
        return data

    def _watch_conditions(
        self,
        grow_id: str,
        limits: SafetyLimits,
        targets: dict[str, TargetRange],
        watch: _WatchData,
    ) -> list[Condition]:
        found: list[Condition] = []
        settings = limits.alerts
        threshold = settings.max_switches_per_hour
        if threshold is not None:
            for device_id, (count, device) in sorted(watch.switches.items()):
                if count < threshold:
                    continue
                found.append(
                    Condition(
                        code=Code.DEVICE_CYCLING.value,
                        severity=Severity.WARNING,
                        message=(
                            f"„{device.name}“ hat in der letzten Stunde {count}-mal automatisch "
                            f"geschaltet (Grenze {threshold}). Das Regelband ist wahrscheinlich "
                            f"zu schmal für die Reaktionszeit, oder die Mindestschaltzeit "
                            f"({device.min_switch_interval_s} s) ist zu kurz."
                        ),
                        grow_id=grow_id,
                        subject_type="device",
                        subject_id=device_id,
                        value=float(count),
                        limit_value=float(threshold),
                    )
                )
        if settings.check_target_consistency:
            found.extend(self._consistency_conditions(grow_id, targets))
        for device in watch.without_power:
            found.append(
                Condition(
                    code=Code.POWER_DATA_MISSING.value,
                    severity=Severity.INFO,
                    message=(
                        f"Für „{device.name}“ ist keine Leistung bekannt — weder gemessen noch "
                        f"als Nennleistung eingetragen. Sein Stromverbrauch fehlt in der "
                        f"Kostenauswertung. Nennleistung unter Geräte → Verwalten eintragen."
                    ),
                    grow_id=grow_id,
                    subject_type="device",
                    subject_id=device.id,
                )
            )
        return found

    @staticmethod
    def _consistency_conditions(grow_id: str, targets: dict[str, TargetRange]) -> list[Condition]:
        """Passen Temperatur-, Feuchte- und VPD-Ziel zusammen? Reine Rechnung, keine Messwerte."""
        temp, hum, vpd_band = (
            targets.get("temperature"),
            targets.get("humidity"),
            targets.get("vpd"),
        )
        if temp is None or hum is None or vpd_band is None:
            return []
        if None in (temp.minimum, temp.maximum, hum.minimum, hum.maximum) or not vpd_band.defined:
            return []
        assert temp.minimum is not None and temp.maximum is not None
        assert hum.minimum is not None and hum.maximum is not None
        found: list[Condition] = []
        # 1. Zulassen die Bereiche von Temperatur und Feuchte das VPD-Ziel überhaupt?
        lowest = vpd(temp.minimum, hum.maximum)
        highest = vpd(temp.maximum, hum.minimum)
        misses = (vpd_band.maximum is not None and lowest > vpd_band.maximum) or (
            vpd_band.minimum is not None and highest < vpd_band.minimum
        )
        if misses:
            found.append(
                Condition(
                    code=Code.TARGETS_INCONSISTENT.value,
                    severity=Severity.WARNING,
                    message=(
                        f"Die Zielbereiche passen nicht zusammen: Temperatur {temp.minimum:g}–"
                        f"{temp.maximum:g} °C und Feuchte {hum.minimum:g}–{hum.maximum:g} % "
                        f"erlauben nur VPD {lowest:.2f}–{highest:.2f} kPa, das VPD-Ziel ist "
                        f"{vpd_band.minimum}–{vpd_band.maximum} kPa. Eine der drei Zielgrössen "
                        f"der Phase muss angepasst werden."
                    ),
                    grow_id=grow_id,
                    subject_type="phase",
                    subject_id="vpd",
                )
            )
            return found
        # 2. Bei der Ziel-Temperatur: liegt die verlangte Feuchte im Feuchtebereich der Phase?
        target_temp = temp.target
        if (
            target_temp is not None
            and vpd_band.minimum is not None
            and vpd_band.maximum is not None
        ):
            need_low = humidity_for_air_vpd(vpd_band.maximum, target_temp)
            need_high = humidity_for_air_vpd(vpd_band.minimum, target_temp)
            if max(need_low, hum.minimum) >= min(need_high, hum.maximum):
                found.append(
                    Condition(
                        code=Code.TARGETS_INCONSISTENT.value,
                        severity=Severity.WARNING,
                        message=(
                            f"Bei der Ziel-Temperatur {target_temp:g} °C verlangt das VPD-Ziel "
                            f"{vpd_band.minimum}–{vpd_band.maximum} kPa eine Feuchte von "
                            f"{need_low:.0f}–{need_high:.0f} %, die Phase erlaubt "
                            f"{hum.minimum:g}–{hum.maximum:g} %. Die Automatik regelt dann nur "
                            f"auf das Feuchteband der Phase."
                        ),
                        grow_id=grow_id,
                        subject_type="phase",
                        subject_id="humidity",
                    )
                )
        return found

    async def _raise(self, condition: Condition, duration_s: int | None = None) -> str | None:
        """Erzeugt einen Alert, falls nicht schon einer offen ist.

        Ein anhaltender Zustand ist **ein** Alert: bei einem offenen wird nur die Dauer
        aktualisiert. Sonst hätte man nach einer Stunde 360 Zeilen für ein Problem.
        """
        async with self._sessions() as session:
            existing = await session.scalar(
                select(Alert).where(
                    Alert.grow_id == condition.grow_id,
                    Alert.code == condition.code,
                    Alert.subject_id == condition.subject_id,
                    Alert.resolved_at.is_(None),
                )
            )
            if existing is not None:
                existing.value = condition.value
                existing.duration_s = duration_s
                await session.commit()
                return None

            alert = Alert(
                grow_id=condition.grow_id,
                severity=condition.severity,
                code=condition.code,
                message=condition.message,
                subject_type=condition.subject_type,
                subject_id=condition.subject_id,
                value=condition.value,
                limit_value=condition.limit_value,
                duration_s=duration_s,
                raised_at=self._clock.now(),
            )
            session.add(alert)
            await session.flush()
            alert_id = alert.id
            channels = await self._channels(session, condition.grow_id, condition.severity.value)
            alert.notified_channels = await self._notify(
                channels, condition, duration_s, session=session
            )
            await session.commit()

        log.warning(
            "Alert ausgeloest",
            extra={
                "code": condition.code,
                "severity": condition.severity.value,
                "subject": condition.subject_id,
            },
        )
        # **Nach** dem Commit: ein Abnehmer, der daraufhin `GET /alerts` aufruft, muss
        # den Alert dort finden. Vor dem Commit veröffentlicht wäre er es nicht —
        # derselbe Grund wie bei `record_state` im Actuation Gateway.
        await self._events.publish(
            AlertRaised(
                occurred_at=self._clock.now(),
                grow_id=condition.grow_id,
                alert_id=alert_id,
                code=condition.code,
                severity=condition.severity.value,
                subject_id=condition.subject_id,
                message=condition.message,
            )
        )
        return alert_id

    async def _publish_resolved(
        self, grow_id: str | None, gone: list[tuple[str, str, str | None]]
    ) -> None:
        """Meldet aufgelöste Alerts, nach dem Commit.

        Als eigene Methode, weil es zwei Wege zur Auflösung gibt: den zyklischen
        Abgleich (`_resolve_gone`) und die ereignisgetriebene Auflösung
        (`_resolve_matching`). Beide müssen dasselbe melden.
        """
        for alert_id, code, subject_id in gone:
            await self._events.publish(
                AlertResolved(
                    occurred_at=self._clock.now(),
                    grow_id=grow_id,
                    alert_id=alert_id,
                    code=code,
                    subject_id=subject_id,
                )
            )

    async def _resolve_gone(
        self, grow_id: str, active_keys: set[tuple[str | None, str, str | None]]
    ) -> list[str]:
        """Löst offene Alerts auf, deren Zustand nicht mehr festgestellt wird."""
        resolved: list[str] = []
        async with self._sessions() as session:
            open_alerts = (
                await session.scalars(
                    select(Alert).where(
                        Alert.grow_id == grow_id,
                        Alert.resolved_at.is_(None),
                        Alert.code.in_(CYCLIC_CODES),
                    )
                )
            ).all()
            gone: list[tuple[str, str, str | None]] = []
            for alert in open_alerts:
                if (grow_id, alert.code, alert.subject_id) in active_keys:
                    continue
                alert.resolved_at = self._clock.now()
                resolved.append(alert.id)
                gone.append((alert.id, alert.code, alert.subject_id))
            if resolved:
                await session.commit()
                log.info("Alerts aufgeloest", extra={"count": len(resolved)})
        await self._publish_resolved(grow_id, gone if resolved else [])
        return resolved

    async def _resolve_matching(
        self, grow_id: str | None, code: str, subject_id: str | None
    ) -> list[str]:
        """Löst offene Alerts auf. Sie werden nicht gelöscht — die Historie zählt (§41)."""
        async with self._sessions() as session:
            open_alerts = (
                await session.scalars(
                    select(Alert).where(
                        Alert.grow_id == grow_id,
                        Alert.code == code,
                        Alert.subject_id == subject_id,
                        Alert.resolved_at.is_(None),
                    )
                )
            ).all()
            resolved: list[str] = []
            gone: list[tuple[str, str, str | None]] = []
            for alert in open_alerts:
                alert.resolved_at = self._clock.now()
                resolved.append(alert.id)
                gone.append((alert.id, alert.code, alert.subject_id))
            if resolved:
                await session.commit()
                log.info("Alert aufgeloest", extra={"code": code, "count": len(resolved)})
        await self._publish_resolved(grow_id, gone if resolved else [])
        return resolved

    # ── Zustellung ─────────────────────────────────────────────────────────────

    async def _channels(
        self, session: AsyncSession, grow_id: str | None, severity: str
    ) -> list[tuple[Channel, NotificationChannel | None]]:
        """Welche Kanäle diesen Alarm bekommen.

        Drei Quellen, und die Reihenfolge ist die ihrer Verlässlichkeit:

        1. **Der lokale Kanal** — die Datenbankzeile selbst, funktioniert ohne Netz (§2).
        2. **Die Sicherheitsgrenzen** (`alerts.webhook_url`, seit WP-014). Der Weg bleibt
           gültig: einen bestehenden abzuschalten, weil ein besserer dazukommt, wäre ein
           Bruch ohne Not. Er erscheint in der Liste als eigener Kanal.
        3. **Angemeldete Kanäle** aus `notification_channel` (WP-033b) — je Grow oder für
           alle, gefiltert nach `min_severity`.

        Die zweite Hälfte jedes Paares ist die Zeile, an der Erfolg oder Fehler vermerkt
        werden. `None` heisst „kein Eintrag in der Tabelle": beim lokalen Kanal und beim
        Webhook aus den Grenzen.
        """
        from alerts.models import NotificationChannel as ChannelRow

        found: list[tuple[Channel, NotificationChannel | None]] = [(LocalChannel(), None)]

        grow = await session.get(Grow, grow_id) if grow_id is not None else None
        if grow is not None:
            limits = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
            if limits.alerts.webhook_url:
                found.append((WebhookChannel(limits.alerts.webhook_url), None))

        rows = (
            await session.scalars(
                select(ChannelRow).where(
                    ChannelRow.enabled.is_(True),
                    or_(ChannelRow.grow_id.is_(None), ChannelRow.grow_id == grow_id),
                )
            )
        ).all()
        for row in rows:
            if not _severe_enough(severity, row.min_severity):
                continue
            try:
                found.append((self._notifiers.create(row.channel_type, dict(row.config)), row))
            except Exception as error:  # noqa: BLE001 — ein kaputter Kanal stoppt die anderen nicht
                # **Ein Kanal, der sich nicht bauen lässt, ist ein stiller Ausfall** — genau
                # das, was §38 verhindern will. Der Grund geht an die Zeile, nicht ins Nichts.
                row.last_error = redact_text(f"{type(error).__name__}: {error}")
                row.last_error_at = self._clock.now()
                log.warning(
                    "Zustellkanal nicht baubar",
                    extra={"kanal": row.name, "art": row.channel_type},
                )
        return found

    async def _notify(
        self,
        channels: list[tuple[Channel, NotificationChannel | None]],
        condition: Condition,
        duration_s: int | None,
        session: AsyncSession | None = None,
    ) -> dict[str, str]:
        """Stellt zu und hält fest, was geklappt hat.

        Ein fehlgeschlagener Versand wird vermerkt, nicht verschwiegen: er sieht sonst
        aus wie „kein Alarm", und das ist der gefährlichste Zustand von allen.

        **Alle Kanäle nebeneinander** (Review P2-3). Vorher lief einer nach dem anderen,
        jeder mit eigenem Timeout: drei tote Webhooks verzögerten die Alarmschleife um die
        Summe ihrer Wartezeiten — und das ist der Fall, in dem der Alarm zählt. Jetzt ist es
        die Wartezeit des langsamsten Kanals, nicht ihre Summe.

        Die Zeilen der Kanäle (`last_success_at`, `last_error`) werden **nach** dem Sammeln
        gesetzt, im aufrufenden Task: `asyncio.gather` läuft nebenläufig, und nebenläufig in
        dieselbe SQLAlchemy-Session zu schreiben ist ein Fehler, der sich erst unter Last
        zeigt.
        """
        grow_name = phase_name = subject_name = unit = None
        if session is not None:
            if condition.grow_id:
                grow = await session.get(Grow, condition.grow_id)
                if grow:
                    grow_name = f"#{grow.number:03d} {grow.name}"
                phase = await current_phase(session, condition.grow_id)
                if phase:
                    phase_name = phase.name
            if condition.subject_type == "sensor_type" and condition.subject_id:
                sensor_type = await session.get(SensorType, condition.subject_id)
                if sensor_type:
                    subject_name, unit = sensor_type.name, sensor_type.unit
            elif condition.subject_type == "device" and condition.subject_id:
                device = await session.get(Device, condition.subject_id)
                if device:
                    subject_name = device.name
        notification = Notification(
            code=condition.code,
            severity=condition.severity.value,
            message=condition.message,
            grow_id=condition.grow_id,
            subject_id=condition.subject_id,
            value=condition.value,
            limit_value=condition.limit_value,
            duration_s=duration_s,
            raised_at=self._clock.now(),
            grow_name=grow_name,
            phase_name=phase_name,
            subject_name=subject_name,
            unit=unit,
            timezone=self._timezone,
        )

        async def send_one(channel: Channel) -> str | None:
            """Der Fehlertext, oder `None` bei Erfolg."""
            try:
                await channel.send(notification)
            except Exception as error:  # noqa: BLE001 — ein Kanal darf die anderen nicht stoppen
                # `redact_text`: `httpx.HTTPStatusError` trägt die volle URL im Text,
                # und bei einem Slack- oder Discord-Webhook **ist der Pfad das
                # Geheimnis**. Diese Zeichenkette landet in `notified_channels` — also
                # in der Datenbank und in `GET /alerts` (Spec §58).
                log.warning(
                    "Alert-Zustellung fehlgeschlagen",
                    extra={"channel": channel.name, "error": str(error)},
                )
                return redact_text(f"failed: {type(error).__name__}: {error}")
            return None

        outcomes = await asyncio.gather(*(send_one(channel) for channel, _ in channels))

        result: dict[str, str] = {}
        for (channel, row), failure in zip(channels, outcomes, strict=True):
            label = row.name if row is not None else channel.name
            if failure is None:
                result[label] = self._clock.now().isoformat()
                if row is not None:
                    row.last_success_at = self._clock.now()
                    row.last_error = None
            else:
                result[label] = failure
                if row is not None:
                    row.last_error = failure
                    row.last_error_at = self._clock.now()
        return result

    # ── Datenzugriff ───────────────────────────────────────────────────────────

    async def _derived_readings(
        self, session: AsyncSession, grow_id: str
    ) -> dict[str, tuple[float, datetime]]:
        """Letzter **berechneter** Wert je Kennzahl (WP-201).

        Abgeleitete Kennzahlen liegen in `derived_metric`, nicht an einem Sensor — sie
        haben kein `last_value`. Bis WP-201 las diese Klasse nur Sensoren, und ein
        `vpd`-Zielbereich lief darum in `quantity not in readings → continue`: **er war da,
        stand in der Oberfläche und löste nie einen Alarm aus.** Die Phasenvorlagen setzen
        ihn seit jeher.

        Nur die Kennzahlen aus `TARGETABLE_METRICS`: Trends und Stabilitätswerte sind
        Aussagen über einen Verlauf, keine Grössen mit einem guten Bereich.

        **Der neueste je Kennzahl, über alle Zonen** — dieselbe Regel wie bei den Sensoren
        eine Funktion weiter unten. Ein Zielbereich der Phase gilt für den Grow, nicht je
        Zone; die zonenweise Betrachtung ist eine eigene Frage (§30).
        """
        namen = [str(metric) for metric in TARGETABLE_METRICS]
        rows = (
            await session.execute(
                select(DerivedMetric.metric, DerivedMetric.value, DerivedMetric.time)
                .where(DerivedMetric.grow_id == grow_id, DerivedMetric.metric.in_(namen))
                .order_by(DerivedMetric.time.desc())
                .limit(200)
            )
        ).all()
        neueste: dict[str, tuple[float, datetime]] = {}
        for metric, value, moment in rows:
            vorhanden = neueste.get(metric)
            if vorhanden is None or moment > vorhanden[1]:
                neueste[metric] = (value, moment)
        return neueste

    async def _readings(
        self, session: AsyncSession, grow_id: str
    ) -> dict[str, tuple[float, datetime]]:
        """Letzter Wert und Zeitpunkt je Messgröße."""
        sensors = (
            await session.scalars(
                select(Sensor).where(
                    Sensor.grow_id == grow_id,
                    Sensor.enabled.is_(True),
                    Sensor.last_value.is_not(None),
                )
            )
        ).all()
        readings: dict[str, tuple[float, datetime]] = {}
        for sensor in sensors:
            if sensor.last_value is None or sensor.last_seen_at is None:
                continue
            current = readings.get(sensor.sensor_type_id)
            if current is None or sensor.last_seen_at > current[1]:
                readings[sensor.sensor_type_id] = (sensor.last_value, sensor.last_seen_at)
        return readings

    async def _targets(self, session: AsyncSession, grow_id: str) -> dict[str, TargetRange]:
        """Die Zielbereiche, die **jetzt** gelten — mit Rampe und Tag/Nacht (WP-088).

        Vorher standen hier die rohen Werte der Phase. Nachts wurde damit der Tagbereich
        geprüft: in der Blüte löste der Nacht-Zielwert von 21 °C einen Alarm „zu kalt"
        aus (Tagbereich ab 22 °C), während 26 °C nachts unbemerkt blieben (Tagbereich bis
        27 °C). Beide Richtungen falsch.
        """
        return (await active_targets(session, grow_id, self._clock.now())).ranges


@dataclass(slots=True)
class _WatchData:
    """Was die Wächter je Zyklus aus der Datenbank brauchen (WP-448)."""

    switches: dict[str, tuple[int, Device]] = field(default_factory=dict)
    without_power: list[Device] = field(default_factory=list)


SEVERITY_ORDER: dict[str, int] = {"info": 0, "warning": 1, "critical": 2}
"""Rangfolge der Schweregrade für den Filter je Kanal.

Als eigene Tabelle und nicht als Reihenfolge im Enum: `severity >= "warning"` wäre bei einer
StrEnum ein Zeichenkettenvergleich (`"critical" < "warning"`, alphabetisch) — richtig
aussehend und falsch.
"""


def _severe_enough(severity: str, minimum: str) -> bool:
    """Ob dieser Alarm den Schwellwert eines Kanals erreicht.

    Unbekannte Werte gelten als **niedrig genug**: ein Kanal mit einer falsch geschriebenen
    Mindestschwere soll zu viel zustellen und nicht zu wenig. Zu viel merkt man, zu wenig
    nicht.
    """
    return SEVERITY_ORDER.get(severity, 99) >= SEVERITY_ORDER.get(minimum, 0)


def _default_registry() -> NotifierRegistry:
    """Ein Register mit den mitgelieferten Kanälen.

    Wird einmal gebaut und geteilt: der Fund über `importlib` und die Entry-Points kostet
    Zeit, und eine Engine je Test würde ihn jedes Mal wiederholen.
    """
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = NotifierRegistry()
        _REGISTRY.discover()
    return _REGISTRY


_REGISTRY: NotifierRegistry | None = None
