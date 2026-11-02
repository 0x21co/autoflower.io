"""Automationsengine (Spec §17, §18, §19).

Deterministisch und unabhängig von AI: dieselben Eingangswerte ergeben immer dieselbe
Entscheidung. Das ist keine Stilfrage — eine Regelung, die man nicht nachrechnen kann,
lässt sich weder prüfen noch begründen (§2).

Die Engine **schaltet nichts.** Sie erzeugt `ProposedAction`-Objekte. Ausgeführt werden
sie vom Actuation Gateway hinter der Safety Policy Engine (ADR-0004, WP-012). Der
Aufbau ist Absicht: so gibt es genau eine Stelle, an der Aktorik entsteht, und die
Engine ist ohne Hardware und ohne Datenbank testbar.

Ablauf:

1. **Zustand einsammeln** — Sensorwerte, abgeleitete Kennzahlen, Gerätezustände,
   aktuelle Phase, Licht an oder aus.
2. **Regeln auswerten** — Trigger, Conditions, Cooldown.
3. **Konflikte auflösen** — wenn mehrere Regeln dasselbe Gerät wollen.
"""

from __future__ import annotations

import enum
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.lighting import LightSchedule, schedule_from
from automation.models import Automation
from automation.pid import FOLLOW_TOLERANCE, Hold, PidState
from automation.pid import step as pid_step
from automation.rules import (
    Action,
    Combine,
    Conditions,
    LightState,
    Priority,
    Rule,
    Source,
    TrendCondition,
    rule_from_row,
)
from core.clock import Clock
from core.logging import get_logger
from core.models import JsonDict
from devices.manager import DeviceManager, DeviceSnapshot
from grow.models import Zone
from grow.phase_templates import merge_night_targets, targets_for_day
from grow.queries import current_phase, light_state, phase_day
from sensors.metrics import DerivedMetricsEngine, MetricValue, TargetRange, parse_targets
from sensors.models import Sensor

log = get_logger(__name__)

UTC_ZONE = ZoneInfo("UTC")
"""Standardzeitzone. Als Vorgabe harmlos, weil `Settings.timezone` denselben Wert hat
— wer sie nicht setzt, bekommt UTC und nicht etwas Geratenes."""


class Skip(enum.StrEnum):
    """Warum eine Regel nicht gegriffen hat.

    Wird protokolliert: eine Regel, die nichts tut, ist ein häufiger Support-Fall, und
    „warum passiert nichts" muss beantwortbar sein (Spec §2).
    """

    DISABLED = "disabled"
    NO_VALUE = "no_value"
    """Der Trigger-Wert fehlt oder ist veraltet."""

    TRIGGER_NOT_MET = "trigger_not_met"
    CONDITION_NOT_MET = "condition_not_met"
    COOLDOWN = "cooldown"
    UNKNOWN_DEVICE = "unknown_device"
    DEVICE_UNUSABLE = "device_unusable"
    NO_CHANGE = "no_change"
    """Die Regel würde den Zustand nicht ändern."""

    NO_TARGET = "no_target"
    """Ein stetiger Regler hat keinen Zielwert: die laufende Phase nennt für diese
    Messgröße keinen (Spec §12). Ohne Ziel gibt es keine Abweichung — und einen
    Zielwert zu erfinden wäre genau das, was §12 verbietet."""

    NO_LIGHT_SCHEDULE = "no_light_schedule"
    """Die laufende Phase hat keinen Lichtplan — oder er ist unlesbar. Der Grund steht
    im Detail; einen Plan zu erfinden wäre schlimmer, als das Licht auszulassen."""

    CONTROLLER_HOLD = "controller_hold"
    """Das Sample-Intervall des Reglers ist noch nicht um — er hat noch gar nicht neu
    gerechnet (WP-482: eine Abweichung in der Totzone landet **nicht** mehr hier,
    sondern rechnet normal weiter und fällt gegebenenfalls unter `NO_CHANGE`)."""

    LOST_CONFLICT = "lost_conflict"

    EVALUATION_ERROR = "evaluation_error"
    """Die Regel ist bei der Auswertung mit einer unerwarteten Ausnahme abgebrochen.

    Fängt `evaluate_rules()` je Regel ab (WP-381, Live-Vorfall) — eine einzelne
    fehlerhafte oder unerwartet geformte Regel darf nicht den ganzen Automationslauf
    für den Grow mitreissen: sonst bleiben Temperatur, Feuchte und Licht **aller**
    anderen Regeln unbeachtet, nur weil eine einzige Regel programmatisch überrascht.
    `detail` trägt Ausnahmetyp und -text, damit der Fehlschlag im Audit Log
    nachvollziehbar bleibt statt stillschweigend zu verschwinden (Spec §2)."""

    HELD = "held"
    """Die Regel würde den Ausgang nicht ändern (er steht schon auf ihrem Zielwert),
    hat aber trotzdem an der Konfliktauflösung teilgenommen und behalten (WP-367). Der
    Unterschied zu `NO_CHANGE`: hier gab es eine echte Konkurrentin — eine andere Regel
    mit niedrigerer Priorität, die etwas anderes wollte und deshalb verloren hat (siehe
    deren `LOST_CONFLICT`-Eintrag). Ohne dieses Mitspielen würde eine Regel, die ihr
    Ziel schon erreicht hat, in jedem folgenden Zyklus keinen Vorschlag mehr machen —
    und eine unwidersprochene, kontinuierlich vorschlagende Regel niedrigerer Priorität
    (etwa ein PID-Regler) würde den Ausgang im nächsten Zyklus zurückdrehen, ohne dass
    die Prioritätsregel je wieder Gelegenheit bekäme, das zu verhindern (live beobachtet
    auf `site-001`, WP-364/WP-367)."""


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """Ein Vorschlag der Engine — noch keine Aktion.

    Trägt alles mit, was die Erklärung in Spec §2 braucht: Vorher, Nachher, Grund,
    Messwerte, auslösende Automation.
    """

    device_id: str
    output: float
    power: bool
    reason: str
    automation_id: str | None
    automation_name: str
    priority: Priority
    from_output: float
    trigger_value: float | None
    inputs: dict[str, Any] = field(default_factory=dict)
    expires_at: datetime | None = None

    duration_s: int | None = None
    """Wie lange die Aktion gelten soll (`action.duration_s` der Regel).

    Wird bis zur Safety Policy durchgereicht: ohne die Dauer lässt sich die geplante
    Wassermenge nicht rechnen, und `max_watering_ml` meldet sich in jedem Zyklus als
    **ungeprüft** statt zu greifen (§35). Bis zum Code-Review endete die Angabe hier —
    `expires_at` trug sie in die Vorschau, nicht in die Prüfung.
    """

    reads_measurements: bool = True
    """Ob der Vorschlag aus einem Messwert hergeleitet ist.

    Nur die Blindflug-Sperre der Safety Policy hängt davon ab (§35): ein Lichtplan
    hängt an der Uhr und darf nicht daran scheitern, dass ein Temperaturfühler
    schweigt. Standard ist `True` — wer es nicht setzt, bekommt die strengere
    Behandlung.
    """

    asserted_only: bool = False
    """Nimmt an der Konfliktauflösung teil, wird aber nicht ausgeführt (WP-367).

    Gesetzt, wenn der Ausgang schon auf dem Zielwert dieser Regel steht — es gibt
    nichts zu befehlen, aber die Regel soll ihre Priorität trotzdem geltend machen
    können, damit eine unwidersprochene Regel niedrigerer Priorität den Ausgang nicht
    im nächsten Zyklus zurückdreht (siehe `Skip.HELD`). `evaluate_rules` entfernt
    diese Einträge aus `result.actions`, bevor sie das Gateway erreichen — „ein
    Vorschlag, der nichts ändert, ist kein Vorschlag" gilt weiterhin für die
    Ausführung, nur eben nicht mehr für die Konfliktauflösung."""

    @property
    def change(self) -> float:
        return self.output - self.from_output

    def describe(self) -> str:
        """Format wie in Spec §2."""
        return (
            f"{self.device_id} {self.from_output:.0f} % → {self.output:.0f} % · "
            f"{self.reason} · Automation: {self.automation_name}"
        )


@dataclass(frozen=True, slots=True)
class SkippedRule:
    """Eine ausgewertete, aber nicht angewandte Regel."""

    automation_id: str | None
    automation_name: str
    skip: Skip
    detail: str | None = None


@dataclass(slots=True)
class ControllerStatus:
    """Wie ein stetiger Regler in diesem Zyklus dastand (WP-467).

    **Nur Zyklen, in denen der Regler wirklich gerechnet hat.** Der Scheduler läuft
    häufiger als das Sample-Intervall des Reglers; ein Zyklus, in dem dieser noch gar
    nicht dran war (`Hold.TOO_SOON`), sagt nichts über ihn aus. Stünde er trotzdem hier
    — als „nicht gesättigt" —, käme ein Wächter bei einem sechsmal schnelleren Scheduler
    nie über seine Schwelle.
    """

    automation_id: str | None
    automation_name: str
    device_id: str
    saturated: bool
    """Der Regler bewegt sich seit diesem Zyklus nicht mehr auf den echten Zielwert der
    Phase zu — trotz spürbarer Abweichung (WP-467, erweitert WP-482).

    Zwei verschiedene Ursachen fallen bewusst auf dasselbe Feld, weil sie für den
    Betreiber dieselbe Aussage sind ("die Regelung tut seit Langem nichts mehr gegen
    diese Abweichung"):

    - **Sättigung:** Das Gerät gibt alles, was es hergibt, und der Messwert verlangt
      weiter mehr. Beim stetigen Regler steht der Ausgang an der Grenze, beim Ein/Aus-
      Gerät (WP-468) läuft es und soll weiterlaufen.
    - **Totzone, aber weit vom Ziel (WP-482):** Toleranz und Totzone verschieben den
      tatsächlichen Ruhepunkt vom Zielwert weg (siehe `pid.PidConfig.effective_target`).
      Das ist gewollt — bis zur eingetragenen Toleranz. Bleibt der Messwert **darüber
      hinaus** vom Zielwert entfernt stehen, obwohl der Regler in der Totzone ruht und
      nichts mehr berechnet, ist das derselbe blinde Fleck wie eine Sättigung: kein
      Fehler, kein blockierter Vorgang, also ohne diese Meldung nirgends sichtbar. Der
      Vorfall, der das aufgedeckt hat, trat am 2026-09-22 auf.

    Für sich genommen beides harmlos — erst wenn es anhält, ist es ein Zielwert, den
    dieses Gerät mit der aktuellen Einstellung nicht erreicht."""

    metric: str
    measurement: float
    target: float
    """Der Wert, den das Gerät erreichen müsste, um zurückfahren zu dürfen: beim PID der
    Zielwert der Phase, beim Ein/Aus-Gerät seine Ausschaltschwelle."""

    output: float

    switching: bool = False
    """Ein/Aus-Gerät statt stetigem Regler (WP-468). Die beiden bekommen verschiedene
    Geduldsfäden: ein Befeuchter läuft in einem trockenen Raum berechtigt länger am Stück,
    als ein PID gesättigt stehen sollte."""


@dataclass(slots=True)
class EvaluationResult:
    """Was ein Durchlauf ergeben hat."""

    actions: list[ProposedAction] = field(default_factory=list)
    skipped: list[SkippedRule] = field(default_factory=list)
    evaluated_at: datetime | None = None

    controllers: list[ControllerStatus] = field(default_factory=list)
    """Zustand der stetigen Regler, die in diesem Zyklus gerechnet haben (WP-467)."""

    controller_states: dict[str, JsonDict] = field(default_factory=dict)
    """Automation-ID → neuer Reglerzustand, der geschrieben werden **muss**.

    Getrennt von der Auswertung, weil eine Probeauswertung (`POST /automations/evaluate`)
    den Regler nicht verändern darf: wer eine Regel durchrechnet, soll den laufenden
    Betrieb nicht anfassen. Geschrieben wird nur mit `persist_controllers=True`.
    """

    def for_device(self, device_id: str) -> ProposedAction | None:
        return next((item for item in self.actions if item.device_id == device_id), None)


@dataclass(slots=True)
class GrowState:
    """Der Zustand, auf dem die Engine entscheidet.

    Als eigenes Objekt, damit die Auswertung ohne Datenbank testbar ist: ein Test baut
    sich den Zustand hin und prüft die Entscheidung.
    """

    now: datetime
    sensors: dict[tuple[str, str], float] = field(default_factory=dict)
    """(Messgröße, Zonen-Schlüssel) → Wert. Zonen-Schlüssel `""` für ohne Zone."""

    metrics: dict[tuple[str, str], float] = field(default_factory=dict)
    devices: dict[str, DeviceSnapshot] = field(default_factory=dict)
    grow_id: str | None = None
    """Der ausgewertete Grow (WP-267). `devices` enthält **alle** Geräte jeder Anlage
    (`DeviceManager.snapshots()` ohne Filter) — ein Rollen-Ziel muss darum selbst nach
    diesem Grow filtern, sonst träfe „Rolle Abluft" auch Geräte fremder Grows."""

    phase: str | None = None
    lights: LightState = LightState.OFF

    targets: dict[str, TargetRange] = field(default_factory=dict)
    """Zielbereiche der laufenden Phase, je Messgröße (Spec §12). Quelle für stetige
    Regler — die Regel selbst nennt keinen Zielwert."""

    light_schedule: LightSchedule | None = None
    """Lichtplan der laufenden Phase (Spec §12)."""

    light_schedule_error: str | None = None
    """Warum der Plan nicht lesbar war. Ein kaputter Plan darf nicht still zu „kein
    Licht" werden — dann sucht man den Fehler an der Lampe."""

    zone: ZoneInfo = UTC_ZONE
    """Zeitzone der Anlage (`Settings.timezone`).

    `now` ist und bleibt UTC. Diese Angabe wird nur gebraucht, um daraus eine
    **Tageszeit** zu machen: „Licht an 06:00" und „nur zwischen 22:00 und 06:00" sind
    Ortszeit gemeint. In UTC gerechnet liefe ein Lichtplan in Mitteleuropa im Sommer
    zwei Stunden falsch — ein Fehler, den man nicht am Code sieht.
    """

    @property
    def local_time(self) -> time:
        """Tageszeit am Standort der Anlage."""
        return self.now.astimezone(self.zone).time()

    def value(self, source_is_metric: bool, key: str, zone: str | None) -> float | None:
        """Holt einen Wert. Ohne Zonenangabe gilt der erste gefundene.

        Bewusst nicht der Mittelwert über alle Zonen: eine Regel für die Abluft soll
        auf die Canopy-Feuchte reagieren, nicht auf ein Mittel aus Canopy und
        Wurzelzone, das keinen Ort beschreibt.
        """
        table = self.metrics if source_is_metric else self.sensors
        if zone is not None:
            return table.get((key, zone))
        for (candidate_key, _), value in table.items():
            if candidate_key == key:
                return value
        return None


def _time_between(moment: time, start: time, end: time) -> bool:
    """Ob eine Uhrzeit im Fenster liegt. Das Fenster darf über Mitternacht gehen."""
    if start <= end:
        return start <= moment <= end
    return moment >= start or moment <= end


def lights_from(snapshots: Iterable[DeviceSnapshot]) -> LightState:
    """Ob das Licht an ist — aus dem **Zustand der Geräte**, nicht aus dem Zeitplan.

    Ein Lichtplan sagt, was sein soll; hier zählt, was ist. Wer von Hand geschaltet
    hat oder wessen Lampe ausgefallen ist, soll die Regeln entsprechend erleben.

    **Während einer Rampe (WP-011c) gilt jeder Ausgang über 0 als „an".** Diese
    Festlegung war offen und ist bewusst so getroffen:

    * Sie beschreibt, was physikalisch passiert — die Lampe zieht Strom und gibt Wärme
      ab, auch bei 20 %.
    * Jede andere Definition bräuchte eine Schwelle, und jede Schwelle wäre erfunden.
      „Ab 50 % gilt an" hat keine Begründung, die man aufschreiben kann.
    * Sie ändert nichts am bisherigen Verhalten bei hartem Schalten. Eine Regel mit
      `lights: off` greift mit Rampe entsprechend später — erst wenn die Abblende
      durch ist. Für die typische Feuchte-Regel nach Lights-Off ist genau das richtig:
      solange die Lampe noch Wärme abgibt, ist der Feuchtigkeitspeak noch nicht da.

    Wer feiner unterscheiden muss, formuliert die Bedingung auf einen Messwert
    (`conditions.metric`) statt auf `lights`.
    """
    return (
        LightState.ON
        if any(snapshot.type == "light" and snapshot.state.is_on for snapshot in snapshots)
        else LightState.OFF
    )


def _read_controller_state(row: Automation | None) -> tuple[PidState, datetime | None]:
    """Liest Reglerzustand und Zeitpunkt der letzten Auswertung.

    Der Zeitpunkt liegt neben dem Zustand und nicht in ihm: `PidState` soll eine reine
    Rechengröße bleiben, ohne Zeitbegriff. Ein unlesbarer Zustand fängt von vorn an
    (siehe `PidState.from_json`) — er ist eine Optimierung, keine Wahrheit.
    """
    if row is None:
        return PidState(), None
    stored = row.controller_state or {}
    state = PidState.from_json(stored.get("pid"))
    raw = stored.get("at")
    at: datetime | None = None
    if isinstance(raw, str):
        try:
            at = datetime.fromisoformat(raw)
        except ValueError:
            at = None
    return state, at


def _write_controller_state(
    state: PidState, now: datetime, confirm: tuple[float | None, int] | None = None
) -> JsonDict:
    data: JsonDict = {"pid": state.as_json(), "at": now.isoformat()}
    if confirm is not None:
        output, cycles = confirm
        data["confirm"] = {"output": output, "cycles": cycles}
    return data


def _read_confirm_state(row: Automation | None) -> tuple[float | None, int]:
    """Zwischenstand der Bestätigungssperre (`PidConfig.confirm_cycles`, WP-500).

    Bewusst neben `PidState`, nicht darin: der Zähler ist eine Entscheidung des
    Aufrufers (wie `no_change_threshold`, an der Geräteschrittweite bemessen), keine
    Rechengrösse des Reglers selbst. Ein unlesbarer Zustand fängt bei „nichts
    ausstehend" an, wie `PidState.from_json` — derselbe Grundsatz.
    """
    if row is None:
        return None, 0
    stored = row.controller_state or {}
    confirm = stored.get("confirm")
    if not isinstance(confirm, dict):
        return None, 0
    output = confirm.get("output")
    cycles = confirm.get("cycles")
    valid_output = (
        output if isinstance(output, int | float) and not isinstance(output, bool) else None
    )
    valid_cycles = cycles if isinstance(cycles, int) and not isinstance(cycles, bool) else 0
    return (float(valid_output) if valid_output is not None else None, valid_cycles)


class RuleEngine:
    """Wertet Regeln aus und erzeugt Vorschläge."""

    def __init__(
        self,
        session: AsyncSession,
        clock: Clock,
        devices: DeviceManager,
        metrics: DerivedMetricsEngine,
        zone: ZoneInfo = UTC_ZONE,
    ) -> None:
        self._session = session
        self._clock = clock
        self._devices = devices
        self._metrics = metrics
        self._zone = zone
        self._pending_controller_states: dict[str, JsonDict] = {}
        self._controller_status: list[ControllerStatus] = []

    # ── Zustand einsammeln ─────────────────────────────────────────────────────

    async def collect_state(self, grow_id: str) -> GrowState:
        """Baut den Entscheidungszustand aus Datenbank und Gerätecache."""
        now = self._clock.now()
        zones = {
            zone.id: zone.key
            for zone in (
                await self._session.scalars(select(Zone).where(Zone.grow_id == grow_id))
            ).all()
        }

        sensors: dict[tuple[str, str], float] = {}
        rows = (
            await self._session.scalars(
                select(Sensor).where(
                    Sensor.grow_id == grow_id,
                    Sensor.enabled.is_(True),
                    Sensor.last_value.is_not(None),
                )
            )
        ).all()
        for sensor in rows:
            if sensor.last_seen_at is None or sensor.last_value is None:
                continue
            # Veraltete Werte fliegen raus: eine Regelentscheidung auf einem zehn
            # Minuten alten Feuchtewert ist geraten, nicht gemessen (Spec §35).
            if (now - sensor.last_seen_at).total_seconds() > sensor.stale_after_s:
                continue
            zone_key = zones.get(sensor.zone_id or "", "")
            sensors[(sensor.sensor_type_id, zone_key)] = sensor.last_value

        metric_values: list[MetricValue] = await self._metrics.compute_now(grow_id)
        metrics = {
            (value.metric.value, zones.get(value.zone_id, "")): value.value
            for value in metric_values
        }

        # Geräte nachladen, die seit dem Start des Hubs dazugekommen sind. Ohne das
        # meldet die Engine ein vorhandenes Gerät als unbekannt — ein Fehler, der
        # schwer zu finden ist, weil in der Datenbank alles richtig steht.
        await self._devices.ensure_loaded()
        snapshots = {snapshot.device_id: snapshot for snapshot in self._devices.snapshots()}
        running = await current_phase(self._session, grow_id)
        phase = running.name if running is not None else None
        # **„Kein Lichtgerät" ist nicht dasselbe wie „Licht aus".**
        #
        # `lights_from` liest den Gerätezustand und liefert `OFF`, wenn gar keine Lampe
        # angelegt ist — es kann beides nicht unterscheiden. Solange die Anlage ihr Licht
        # selbst schaltet, ist das folgenlos. In einem Aufbau nach Spec §77, in dem die
        # Lampe einem Hersteller-Controller gehört und nur Abluft und Entfeuchter an der
        # Plattform hängen, wäre es das nicht: es gälten rund um die Uhr die
        # Nacht-Zielbereiche, und eine Regel mit `lights: on` würde nie greifen.
        #
        # Gibt es eine Lampe, gilt weiter ihr Zustand — was **ist**, nicht was sein soll.
        # Gibt es keine, wird gefragt wie in der Überwachung: Lichtsensor, sonst
        # Lichtplan der Phase.
        if any(snapshot.type == "light" for snapshot in snapshots.values()):
            lights = lights_from(snapshots.values())
        else:
            beobachtet = await light_state(self._session, grow_id, running, now, self._zone)
            lights = LightState.ON if beobachtet.lights_on else LightState.OFF

        # **Mit Rampe und mit Tag/Nacht.** Der Sollwert eines PID-Reglers kommt von hier;
        # würde die Rampe nur die Hysterese-Schwellen verschieben (die die Regelsynthese
        # selbst rechnet) und nicht den Sollwert, führen beide in der späten Blüte
        # auseinander: die Schaltgeräte hielten 25 °C und der Regler zöge auf 22 °C.
        #
        # **Der Lichtzustand kommt hier aus den Geräten**, nicht aus dem Lichtplan wie in
        # `grow.queries.active_targets`. Das ist kein Versehen: die Engine *schaltet* die
        # Lampe, ihr eigener Gerätezustand ist die Wahrheit. Eine Anlage, die nur
        # beobachtet, hat oft gar kein Lichtgerät — dort wäre „kein Gerät an, also
        # dunkel" das ganze Jahr über falsch, und deshalb rechnet die Überwachung anders.
        targets = (
            parse_targets(
                merge_night_targets(
                    targets_for_day(
                        dict(running.targets), dict(running.ramps), phase_day(running, now)
                    ),
                    lights_on=lights is LightState.ON,
                )
            )
            if running is not None
            else {}
        )

        light_schedule: LightSchedule | None = None
        light_error: str | None = None
        if running is not None:
            try:
                light_schedule = schedule_from(dict(running.light_schedule))
            except ValueError as error:
                light_error = str(error)

        return GrowState(
            now=now,
            sensors=sensors,
            metrics=metrics,
            devices=snapshots,
            grow_id=grow_id,
            phase=phase,
            lights=lights,
            targets=targets,
            light_schedule=light_schedule,
            light_schedule_error=light_error,
            zone=self._zone,
        )

    async def load_rules(self, grow_id: str) -> list[tuple[Automation | None, Rule]]:
        """Lädt die Regeln eines Grows samt der globalen (ohne `grow_id`)."""
        rows = (
            await self._session.scalars(
                select(Automation)
                .where((Automation.grow_id == grow_id) | (Automation.grow_id.is_(None)))
                .order_by(Automation.name)
            )
        ).all()

        rules: list[tuple[Automation | None, Rule]] = []
        for row in rows:
            try:
                rules.append((row, rule_from_row(row)))
            except ValueError as error:
                # Eine unlesbare Regel wird gemeldet und übersprungen. Sie stillschweigend
                # als „trifft nicht zu" zu behandeln wäre schlimmer: der Benutzer glaubt,
                # sie sei aktiv.
                log.warning(
                    "Regel unlesbar",
                    extra={"automation": row.name, "error": str(error)},
                )
        return rules

    # ── Auswerten ──────────────────────────────────────────────────────────────

    async def evaluate(
        self, grow_id: str, *, persist_controllers: bool = False
    ) -> EvaluationResult:
        """Wertet die Regeln eines Grows aus.

        `persist_controllers` schreibt die neuen Reglerzustände in die Datenbank. Der
        Standard ist `False`, damit eine Probeauswertung (`POST /automations/evaluate`)
        den laufenden Betrieb nicht anfasst: wer eine Regel durchrechnet, würde sonst
        den Integrator eines echten Reglers verstellen.
        """
        state = await self.collect_state(grow_id)
        rules = await self.load_rules(grow_id)
        result = self.evaluate_rules(rules, state)
        if persist_controllers and result.controller_states:
            await self.store_controller_states(result.controller_states)
        return result

    async def store_controller_states(self, states: dict[str, JsonDict]) -> None:
        """Schreibt Reglerzustände. Committet **nicht** — das macht der Aufrufer."""
        for automation_id, payload in states.items():
            row = await self._session.get(Automation, automation_id)
            if row is None:
                continue
            row.controller_state = payload

    async def align_controller_outputs(self, actions: Sequence[ProposedAction]) -> None:
        """Merkt den nach einer optionalen Adaption tatsächlich vorgeschlagenen Ausgang.

        Der PID schreibt seinen Zustand, bevor der Vorschlag das Gateway erreicht. Ändert
        der Digital Twin den Vorschlag danach, muss ``last_output`` mitgehen; sonst hält der
        PID den eigenen adaptierten Ausgang im nächsten Zyklus für eine externe Begrenzung
        und stoppt den Integrator dauerhaft. Committet nicht.
        """
        for action in actions:
            if action.automation_id is None or "pid_error" not in action.inputs:
                continue
            row = await self._session.get(Automation, action.automation_id)
            if row is None:
                continue
            payload = dict(row.controller_state or {})
            pid = dict(payload.get("pid") or {})
            pid["last_output"] = action.output
            row.controller_state = {**payload, "pid": pid}

    def evaluate_rules(
        self, rules: Sequence[tuple[Automation | None, Rule]], state: GrowState
    ) -> EvaluationResult:
        """Wertet Regeln gegen einen Zustand aus. Ohne Datenbank, ohne Hardware.

        `None` als Zeile ist erlaubt: damit lässt sich eine noch nicht gespeicherte
        Regel durchrechnen, bevor man sie anlegt. Ohne Zeile gibt es keinen Cooldown —
        eine Probeauswertung soll nicht am Cooldown der letzten echten Aktion hängen.
        """
        result = EvaluationResult(evaluated_at=state.now)
        candidates: list[ProposedAction] = []
        self._pending_controller_states = {}
        self._controller_status = []

        for row, rule in rules:
            identity = (row.id if row else None, rule.name)
            try:
                outcomes = self._evaluate_one(row, rule, state)
            except Exception as error:  # eine Regel darf den Lauf nicht mitreissen (WP-381)
                # Eine unerwartete Regelform oder ein Programmfehler in einer einzigen
                # Regel darf nicht den ganzen Zyklus für den Grow abbrechen (WP-381,
                # Live-Vorfall: eine Grundlast-Regel liess den `assert` der Engine
                # scheitern und legte damit Temperatur-, Feuchte- und Lichtregelung
                # desselben Grows gleich mit lahm). Jede andere Regel muss trotzdem
                # ausgewertet werden — der Fehlschlag geht als `SkippedRule` ins Audit
                # Log statt stillschweigend den Lauf zu beenden (Spec §2).
                log.exception(
                    "Regelauswertung fehlgeschlagen",
                    extra={"automation": rule.name, "error": str(error)},
                )
                result.skipped.append(
                    self._skip(
                        identity,
                        Skip.EVALUATION_ERROR,
                        f"{type(error).__name__}: {error}",
                    )
                )
                continue
            for outcome in outcomes:
                if isinstance(outcome, SkippedRule):
                    result.skipped.append(outcome)
                else:
                    candidates.append(outcome)

        # Wie viele Vorschläge je Gerät angekommen sind — vor der Konfliktauflösung,
        # denn danach ist ein verlorener Vorschlag nur noch ein `SkippedRule` ohne
        # Geräte-Bezug. Entscheidet unten, ob ein gehaltener Ausgang tatsächlich
        # etwas verteidigt hat (`Skip.HELD`) oder mangels Konkurrenz einfach nichts zu
        # tun hatte (`Skip.NO_CHANGE`, wie vor WP-367).
        contested_devices = {
            device_id
            for device_id, count in Counter(c.device_id for c in candidates).items()
            if count > 1
        }

        winners, lost = self._resolve_conflicts(candidates)
        result.skipped.extend(lost)

        # **Gehaltene Ausgänge werden nicht ausgeführt** (WP-367) — sie haben die
        # Konfliktauflösung nur gewonnen, um eine echte Änderung niedrigerer Priorität
        # abzuwehren (siehe `ProposedAction.asserted_only`, `Skip.HELD`). Ohne diesen
        # Schnitt bekäme das Actuation Gateway in jedem Zyklus denselben Befehl erneut,
        # den das Gerät längst ausführt.
        for winner in winners:
            if winner.asserted_only:
                skip = Skip.HELD if winner.device_id in contested_devices else Skip.NO_CHANGE
                result.skipped.append(
                    self._skip(
                        (winner.automation_id, winner.automation_name),
                        skip,
                        f"{winner.device_id} bleibt bei {winner.output:g} %",
                    )
                )
            else:
                result.actions.append(winner)

        result.controller_states = self._pending_controller_states
        result.controllers = self._controller_status
        return result

    def _evaluate_one(
        self, row: Automation | None, rule: Rule, state: GrowState
    ) -> list[ProposedAction | SkippedRule]:
        """Wertet eine Regel aus — bei einem Rollen-Ziel (WP-267) für **jedes**
        betroffene Gerät unabhängig, sonst für das eine genannte Gerät.

        Eine Liste, auch im Ein-Geräte-Fall: der Aufrufer (`evaluate_rules`) muss
        zwischen „ein Ergebnis" und „mehrere Ergebnisse derselben Regel" nicht
        unterscheiden.
        """
        identity = (row.id if row else None, rule.name)

        if not rule.enabled:
            return [self._skip(identity, Skip.DISABLED)]

        if rule.action.role is not None:
            device_ids = sorted(
                device_id
                for device_id, snapshot in state.devices.items()
                if snapshot.role == rule.action.role
                and (state.grow_id is None or snapshot.grow_id == state.grow_id)
            )
            if not device_ids:
                return [
                    self._skip(
                        identity,
                        Skip.UNKNOWN_DEVICE,
                        f"keine Geräte mit Rolle '{rule.action.role.value}'",
                    )
                ]
            return [
                self._evaluate_for_device(row, rule, state, device_id, identity)
                for device_id in device_ids
            ]

        assert rule.action.device is not None  # das Schema erzwingt genau eines von beiden
        return [self._evaluate_for_device(row, rule, state, rule.action.device, identity)]

    @staticmethod
    def _skip(
        identity: tuple[str | None, str], reason: Skip, detail: str | None = None
    ) -> SkippedRule:
        return SkippedRule(
            automation_id=identity[0], automation_name=identity[1], skip=reason, detail=detail
        )

    def _last_triggered_for(
        self, row: Automation | None, rule: Rule, device_id: str
    ) -> datetime | None:
        """Wann diese Regel für **dieses** Gerät zuletzt griff (Spec §19, Cooldown).

        Ein Geräte-Ziel nutzt die bestehende Spalte `last_triggered_at` unverändert.
        Ein Rollen-Ziel braucht **je Gerät** einen eigenen Zeitpunkt — zwei Ventilatoren
        an zwei Zonen takten unabhängig (WP-267) —, dafür steht in `controller_state`
        (ohnehin JSONB, sonst nur vom PID-Regler benutzt und mit `role` gar nicht
        kombinierbar) additiv ein zweiter Schlüssel `device_cooldowns`.
        """
        if row is None:
            return None
        if rule.action.role is None:
            return row.last_triggered_at
        raw = (row.controller_state or {}).get("device_cooldowns", {}).get(device_id)
        return datetime.fromisoformat(raw) if raw else None

    def _evaluate_for_device(
        self,
        row: Automation | None,
        rule: Rule,
        state: GrowState,
        device_id: str,
        identity: tuple[str | None, str],
    ) -> ProposedAction | SkippedRule:
        def skipped(reason: Skip, detail: str | None = None) -> SkippedRule:
            return self._skip(identity, reason, detail)

        snapshot = state.devices.get(device_id)
        if snapshot is None:
            return skipped(Skip.UNKNOWN_DEVICE, device_id)
        if not snapshot.usable:
            return skipped(
                Skip.DEVICE_UNUSABLE, snapshot.driver_error or snapshot.health.status.value
            )

        unmet_early = self._unmet_condition(rule.conditions, state)

        # Der Lichtplan und das Uhrzeitfenster brauchen keinen Messwert — sie hängen an
        # der Uhr. Darum vor der Wertabfrage, die sonst mit `no_value` abweisen würde.
        if rule.trigger.source is Source.CLOCK:
            if unmet_early is not None:
                return skipped(Skip.CONDITION_NOT_MET, unmet_early)
            if rule.trigger.window is not None:
                return self._evaluate_schedule(
                    row, rule, state, snapshot, device_id, identity, skipped
                )
            return self._evaluate_light(rule, state, snapshot, device_id, skipped)

        assert rule.trigger.key is not None  # das Schema erzwingt es für sensor/metric
        value = state.value(
            rule.trigger.source is Source.METRIC, rule.trigger.key, rule.trigger.zone
        )
        if value is None:
            return skipped(Skip.NO_VALUE, rule.trigger.key)

        if unmet_early is not None:
            return skipped(Skip.CONDITION_NOT_MET, unmet_early)

        if rule.action.pid is not None:
            return self._evaluate_pid(row, rule, state, snapshot, device_id, value, skipped)

        currently_on = snapshot.state.is_on
        secondary_value: float | None = None
        holding = False
        if rule.trigger.hysteresis is not None:
            wants_on = rule.trigger.hysteresis.should_be_on(value, currently_on)
            description = rule.trigger.hysteresis.describe()

            # UND fürs Einschalten/ODER fürs Ausschalten (WP-296) oder umgekehrt,
            # ODER fürs Einschalten/UND fürs Ausschalten (WP-297) — je nach
            # `secondary.combine`, siehe `Combine` im Modulkopf von
            # `automation/rules.py`. Beide Teilergebnisse kommen aus demselben,
            # bereits geprüften `Hysteresis.should_be_on()`; nur die Verknüpfung
            # unterscheidet sich.
            secondary = rule.trigger.secondary
            if secondary is not None:
                secondary_value = state.value(
                    secondary.source is Source.METRIC, secondary.key, secondary.zone
                )
                if secondary_value is None:
                    return skipped(Skip.NO_VALUE, secondary.key)
                wants_on_secondary = secondary.hysteresis.should_be_on(
                    secondary_value, currently_on
                )
                if secondary.combine is Combine.OR_ON_AND_OFF:
                    wants_on = wants_on or wants_on_secondary
                    joiner = "ODER"
                else:
                    wants_on = wants_on and wants_on_secondary
                    joiner = "UND"
                description = f"{description} {joiner} {secondary.describe()}"

            # WP-468: Ein Gerät, das läuft und weiter laufen soll, erzeugt keinen
            # Audit-Eintrag — es ändert sich ja nichts. Genau so lief der Befeuchter aus
            # WP-466 fünfzehn Stunden durch, ohne je seine Ausschaltschwelle zu erreichen
            # (die gegen die auf Anschlag laufende Abluft unerreichbar war). Der Wächter
            # aus WP-467 braucht den Zustand, um die Dauer messen zu können.
            abschaltpunkt = rule.trigger.hysteresis.release_point()
            if abschaltpunkt is not None and rule.trigger.secondary is None:
                self._controller_status.append(
                    ControllerStatus(
                        automation_id=row.id if row else None,
                        automation_name=rule.name,
                        device_id=device_id,
                        saturated=wants_on and currently_on,
                        metric=rule.trigger.key,
                        measurement=value,
                        target=abschaltpunkt,
                        output=snapshot.state.output,
                        switching=True,
                    )
                )

            if wants_on == currently_on:
                return skipped(Skip.NO_CHANGE, description)
            triggered = True
        elif rule.trigger.continuous:
            # Grundlast/Dauerbetrieb ohne PID (WP-381) — Umluft, Zuluft oder ein
            # „dunkel"-Ausgang ohne Lichtplan (`automation/synthesis.py`). Kein
            # Schwellwert und keine Hysterese: die Regel will ihren festen Ausgang
            # anwenden, sobald Gerät, Conditions und Cooldown das zulassen — es gibt
            # kein Ein/Aus, gegen das `wants_on` abzugleichen wäre. `Trigger.continuous`
            # verbietet `action.delta` (siehe dessen Validator), darum ist
            # `_target_output_raw` hier eindeutig: Regelvorgabe → Constraints → Grenzen.
            # Steht der Ausgang schon auf dem Zielwert, sorgt die gemeinsame
            # `asserted_only`-Prüfung unten für `Skip.NO_CHANGE`/`Skip.HELD` — genau wie
            # `Trigger.continuous` es verspricht ("die Engine meldet NO_CHANGE, sobald
            # der Ausgang schon stimmt").
            triggered = True
            wants_on = True
        else:
            assert rule.trigger.threshold is not None
            triggered = rule.trigger.threshold.matches(value)
            wants_on = True
            if not triggered and self._is_holding(rule, snapshot, value):
                # **Halten statt Loslassen** (WP-433): die Regel hat den Ausgang gesetzt, er
                # liegt noch an, und der Wert ist noch nicht bis `release` zurückgekehrt. Ohne
                # das verstummte die Regel, sobald der Wert knapp unter die Schwelle fiel —
                # und ein kontinuierlicher Regler auf demselben Gerät (PID) drehte den Ausgang
                # zurück, worauf der Wert wieder stieg (live auf `site-001`, Abluft).
                triggered = True
                holding = True
            if not triggered:
                return skipped(Skip.TRIGGER_NOT_MET, f"{rule.trigger.key}={value:g}")

        if not triggered:
            return skipped(Skip.TRIGGER_NOT_MET)

        # **Der Cooldown gilt nur für echte Änderungen, nicht fürs Halten** (WP-367).
        # Steht der Ausgang schon auf dem Zielwert dieser Regel, gibt es nichts zu
        # verzögern — im Gegenteil: ein Cooldown würde die Regel genau dann verstummen
        # lassen, wenn sie ihre Priorität gegen eine andere, kontinuierlich
        # vorschlagende Regel verteidigen muss (siehe `Skip.HELD`).
        target = self._target_output_raw(rule, snapshot, wants_on)
        asserted_only = abs(target - snapshot.state.output) < 0.01

        if not asserted_only:
            last_triggered = self._last_triggered_for(row, rule, device_id)
            if row is not None and rule.cooldown_s > 0 and last_triggered is not None:
                elapsed = (state.now - last_triggered).total_seconds()
                if elapsed < rule.cooldown_s:
                    return skipped(
                        Skip.COOLDOWN, f"{elapsed:.0f}s von {rule.cooldown_s}s vergangen"
                    )

        reason = self._reason(rule, value, secondary_value)
        if holding:
            assert rule.trigger.threshold is not None
            reason += (
                f" — Ausgang wird gehalten, bis der Wert {rule.trigger.threshold.release:g} "
                "erreicht"
            )
        expires_at = (
            state.now + timedelta(seconds=rule.action.duration_s)
            if rule.action.duration_s
            else None
        )
        inputs: dict[str, Any] = {
            "trigger": rule.trigger.key,
            "trigger_value": value,
            "phase": state.phase,
            "lights": state.lights.value,
        }
        if holding:
            inputs["holding"] = True
        if rule.trigger.secondary is not None:
            inputs["secondary_trigger"] = rule.trigger.secondary.key
            inputs["secondary_value"] = secondary_value
        return ProposedAction(
            device_id=device_id,
            output=target,
            power=target > 0.0,
            reason=reason,
            automation_id=identity[0],
            automation_name=rule.name,
            priority=rule.priority,
            from_output=snapshot.state.output,
            trigger_value=value,
            inputs=inputs,
            expires_at=expires_at,
            duration_s=rule.action.duration_s,
            asserted_only=asserted_only,
        )

    def _evaluate_light(
        self,
        rule: Rule,
        state: GrowState,
        snapshot: DeviceSnapshot,
        device_id: str,
        skipped: Callable[..., SkippedRule],
    ) -> ProposedAction | SkippedRule:
        """Dem Lichtplan der laufenden Phase folgen (Spec §12, §20).

        Kein Cooldown und keine Hysterese: der Plan **ist** der Sollwert, und eine
        Rampe besteht aus vielen kleinen Schritten. Das Schema erzwingt darum
        `cooldown: 0`. Dass jeder Schritt einen Audit-Eintrag erzeugt, ist gewollt —
        die Rampe soll im Protokoll sichtbar sein, nicht als Sprung erscheinen.
        """
        action = rule.action.light
        assert action is not None

        if state.light_schedule_error is not None:
            # Ein kaputter Plan darf nicht still zu „kein Licht" werden.
            return skipped(Skip.NO_LIGHT_SCHEDULE, state.light_schedule_error)
        if state.light_schedule is None:
            return skipped(
                Skip.NO_LIGHT_SCHEDULE,
                f"Phase {state.phase} hat keinen Lichtplan"
                if state.phase
                else "keine laufende Phase",
            )

        planned = state.light_schedule.output_at(state.local_time)
        output = min(planned, action.maximum)
        output = rule.constraints.clamp(output)

        low, high = snapshot.effective_limits()
        # Aus ist 0: `min_output` gilt für den Betrieb, nicht für das Ausschalten.
        # Für eine Lampe mit `min_output` ist das wesentlich — eine Rampe, die bei
        # 20 % endet und dort hängen bleibt, wäre kein Ausschalten.
        output = min(max(output, low), high) if output > 0.0 else 0.0
        output = round(output, 2)

        if abs(output - snapshot.state.output) < 0.01:
            return skipped(Skip.NO_CHANGE, f"bleibt bei {output:g} %")

        return ProposedAction(
            device_id=device_id,
            output=output,
            power=output > 0.0,
            reason=(
                f"Lichtplan {state.light_schedule.describe()} · "
                f"um {state.local_time:%H:%M} Ortszeit sind das {planned:.0f} %"
            ),
            automation_id=None,
            automation_name=rule.name,
            priority=rule.priority,
            from_output=snapshot.state.output,
            trigger_value=None,
            inputs={
                "trigger": "clock",
                "planned": planned,
                "phase": state.phase,
                "light_schedule": state.light_schedule.describe(),
            },
            # Der Plan hängt an der Uhr, nicht an einem Sensor — die Blindflug-Sperre
            # (§35) darf die Pflanze nicht wegen eines stillen Fühlers ins Dunkel
            # stellen. Alle anderen Grenzen gelten weiter.
            reads_measurements=False,
        )

    def _evaluate_schedule(
        self,
        row: Automation | None,
        rule: Rule,
        state: GrowState,
        snapshot: DeviceSnapshot,
        device_id: str,
        identity: tuple[str | None, str],
        skipped: Callable[..., SkippedRule],
    ) -> ProposedAction | SkippedRule:
        """Ein Gerät nach einem Uhrzeitfenster schalten (Spec §18).

        Kein Messwert und keine Hysterese: das Fenster hat zwei feste Grenzen und
        genau zwei Übergänge am Tag — anders als bei einer Messgröße (Spec §19) gibt
        es nichts, das um eine einzige Schwelle flattern könnte.
        """
        window = rule.trigger.window
        assert window is not None
        start, end = window
        wants_on = _time_between(state.local_time, start, end)
        currently_on = snapshot.state.is_on
        if wants_on == currently_on:
            return skipped(Skip.NO_CHANGE, f"{start:%H:%M}–{end:%H:%M}")

        last_triggered = self._last_triggered_for(row, rule, device_id)
        if row is not None and rule.cooldown_s > 0 and last_triggered is not None:
            elapsed = (state.now - last_triggered).total_seconds()
            if elapsed < rule.cooldown_s:
                return skipped(Skip.COOLDOWN, f"{elapsed:.0f}s von {rule.cooldown_s}s vergangen")

        target = self._target_output(rule, snapshot, wants_on)
        if target is None:
            return skipped(Skip.NO_CHANGE)

        expires_at = (
            state.now + timedelta(seconds=rule.action.duration_s)
            if rule.action.duration_s
            else None
        )
        return ProposedAction(
            device_id=device_id,
            output=target,
            power=target > 0.0,
            reason=(
                f"Zeitfenster {start:%H:%M}–{end:%H:%M} Ortszeit "
                f"(aktuell {state.local_time:%H:%M})"
            ),
            automation_id=identity[0],
            automation_name=rule.name,
            priority=rule.priority,
            from_output=snapshot.state.output,
            trigger_value=None,
            inputs={
                "trigger": "clock",
                "window": f"{start:%H:%M}-{end:%H:%M}",
                "phase": state.phase,
                "lights": state.lights.value,
            },
            expires_at=expires_at,
            duration_s=rule.action.duration_s,
            # Das Fenster hängt an der Uhr, nicht an einem Sensor — die
            # Blindflug-Sperre (§35) darf nicht wegen eines stillen Fühlers greifen,
            # den diese Regel gar nicht braucht.
            reads_measurements=False,
        )

    def _evaluate_pid(
        self,
        row: Automation | None,
        rule: Rule,
        state: GrowState,
        snapshot: DeviceSnapshot,
        device_id: str,
        value: float,
        skipped: Callable[..., SkippedRule],
    ) -> ProposedAction | SkippedRule:
        """Einen stetigen Regler auswerten (Spec §20).

        Kein Cooldown: der Regler hat sein eigenes Sample-Intervall, und zwei
        Zeitschranken übereinander würden bedeuten, dass die wirksame nicht mehr
        ablesbar ist. Das Schema erzwingt darum `cooldown: 0` für PID-Regeln.
        """
        config = rule.action.pid
        assert config is not None
        assert rule.trigger.key is not None  # eine PID-Regel hat immer eine Messgröße

        target_range = state.targets.get(rule.trigger.key)
        if target_range is None or target_range.target is None:
            return skipped(Skip.NO_TARGET, f"{rule.trigger.key} in Phase {state.phase}")

        previous, last_at = _read_controller_state(row)
        dt_s = (
            (state.now - last_at).total_seconds()
            if last_at is not None
            else config.sample_interval_s
        )

        result = pid_step(
            config,
            previous,
            measurement=value,
            target=target_range.target,
            dt_s=dt_s,
            # Rückmeldung für das Anti-Windup: was das Gerät wirklich führt. Bei
            # Autonomie-Level 0 oder einer Begrenzung durch die Safety Policy kommt der
            # Vorschlag nicht an — dann darf der Integrator nicht weiterlaufen (§34, §3).
            applied=snapshot.state.output,
            # Ein gestuftes Gerät (z. B. AC-Infinity-Abluft mit zehn Stufen, WP-348)
            # rundet jeden Befehl auf die nächste Stufe — das ist kein ausbleibender
            # Befehl, sondern erwartetes Runden. Ohne die weitere Toleranz hielte der
            # Integrator bei jedem Zyklus fälschlich an (siehe pid.FOLLOW_TOLERANCE).
            follow_tolerance=max(
                FOLLOW_TOLERANCE, (snapshot.capabilities.output_step or 0.0) / 2.0
            ),
        )

        # Der Zustand wird **immer** fortgeschrieben, auch wenn nichts gestellt wird:
        # die verstrichene Zeit und der letzte Messwert gehen sonst verloren, und der
        # Regler kommt nie über sein Sample-Intervall.
        #
        # **Die Bestätigungssperre muss hier ausdrücklich mitgeführt werden (Fund
        # 2026-09-26, live beobachtet).** Der Scheduler tickt alle 10 s
        # (`automation/scheduler.py`), ein Regler rechnet aber typischerweise nur alle
        # 60 s neu (`sample_interval_s`) — dazwischen liegen mehrere `Hold.TOO_SOON`-
        # Zyklen, die diese Zeile trotzdem durchlaufen. Ohne `confirm=` hier würde jeder
        # dieser Zwischenzyklen den gerade erst gesetzten Zähler aus dem
        # Bestätigungs-Block unten (der nur bei einer echten Neuberechnung läuft) wieder
        # auf „nichts ausstehend" zurücksetzen, bevor der nächste echte Zyklus ihn lesen
        # kann — der Zähler käme dadurch nie über 1 hinaus, und eine nötige Änderung
        # (hier: der Befeuchter sollte ausschalten) würde **nie** bestätigt und **nie**
        # verschickt. Der bestehende, zuletzt persistierte Stand wird darum unverändert
        # weitergereicht; der Bestätigungs-Block unten überschreibt ihn bei Bedarf mit
        # dem tatsächlich neuen Stand, im selben Aufruf.
        if row is not None:
            self._pending_controller_states[row.id] = _write_controller_state(
                result.state,
                state.now,
                confirm=_read_confirm_state(row) if config.confirm_cycles > 0 else None,
            )

        # Nur Zyklen vermerken, in denen der Regler wirklich gerechnet hat (siehe
        # `ControllerStatus`). `TOO_SOON` heisst „war noch nicht dran" und sagt nichts.
        #
        # Die Totzone ist normalerweise eine Aussage „nah genug" — aber „nah" heisst
        # hier "nah am Ruhepunkt (Ziel ± Toleranz)", nicht am Ziel selbst (WP-482). Bleibt
        # der Messwert über die eingetragene Toleranz hinaus vom echten Ziel entfernt,
        # während der Regler in der Totzone gar nicht mehr rechnet, ist das derselbe
        # blinde Fleck wie eine Sättigung — siehe `ControllerStatus.saturated`.
        if result.hold is not Hold.TOO_SOON:
            self._controller_status.append(
                ControllerStatus(
                    automation_id=row.id if row else None,
                    automation_name=rule.name,
                    device_id=device_id,
                    saturated=result.saturated
                    or (
                        result.hold is Hold.IN_DEADBAND
                        and abs(value - target_range.target) > config.tolerance
                    ),
                    metric=rule.trigger.key,
                    measurement=value,
                    target=target_range.target,
                    output=snapshot.state.output,
                )
            )

        if result.output is None:
            # Nur noch `Hold.TOO_SOON` — die Totzone liefert seit WP-482 immer einen
            # echten Ausgang (siehe pid.py Modul-Docstring).
            return skipped(Skip.CONTROLLER_HOLD, result.describe())

        output = rule.constraints.clamp(result.output)
        low, high = snapshot.effective_limits()
        output = min(max(output, low), high) if output > 0.0 else 0.0
        output = round(output, 2)

        adaptive_low = max(
            config.minimum,
            low,
            rule.constraints.min_output if rule.constraints.min_output is not None else 0.0,
        )
        adaptive_high = min(
            config.maximum,
            high,
            rule.constraints.max_output if rule.constraints.max_output is not None else 100.0,
        )

        # Ab welcher Änderung ein neuer Befehl das Gerät überhaupt erreicht (WP-482):
        # bei einem gestuften Gerät (z. B. AC-Infinity-Abluft mit zehn Stufen, WP-348)
        # bewirkt eine Änderung unter einer halben Stufe ohnehin nichts — den Befehl
        # trotzdem zu schicken wäre reiner Verschleiss ohne Wirkung. Das ist derselbe
        # Gedanke wie bei `follow_tolerance` oben, nur umgekehrt: dort geht es darum,
        # ein Rundungsrauschen nicht als ausbleibenden Befehl misszuverstehen, hier
        # darum, ein Rundungsrauschen nicht als nötigen Befehl misszuverstehen. Der
        # Verschleissschutz, den früher allein die Totzone der Messgrösse trug, liegt
        # jetzt hier — an der Schrittweite des Geräts, nicht an der Messgrösse.
        no_change_threshold = max(0.01, (snapshot.capabilities.output_step or 0.0) / 2.0)
        if abs(output - snapshot.state.output) < no_change_threshold:
            # `last_output` darf hier nicht der frisch gerechnete (aber unversandte)
            # Wert bleiben, den `result.state` oben schon vorsorglich eingetragen hat
            # (WP-482, per Backtest an echten Messdaten gefunden): sonst weicht der
            # interne Zustand vom tatsächlich angewandten Ausgang ab, obwohl gar kein
            # Befehl ausblieb — und das Anti-Windup (`not_following`, `pid.py`) hält
            # beim nächsten Zyklus fälschlich an, weil es genau diese Abweichung als
            # „Gerät folgt nicht" liest. Der Ausgang bleibt ja tatsächlich der alte.
            if row is not None:
                self._pending_controller_states[row.id] = _write_controller_state(
                    replace(result.state, last_output=snapshot.state.output), state.now
                )
            return skipped(Skip.NO_CHANGE, f"bleibt bei {output:g} %")

        # Bestätigungssperre (WP-500): siehe `PidConfig.confirm_cycles`. Nur relevant für
        # Geräte, die das ausdrücklich konfiguriert haben (Vorgabe 0 — kein Unterschied
        # zum bisherigen Verhalten). Greift erst hier, nach dem reinen Rundungsfilter
        # oben, damit ein Ausreisser innerhalb der Geräteschrittweite den Zähler nicht
        # unnötig bewegt.
        if config.confirm_cycles > 0:
            pending_output, pending_cycles = _read_confirm_state(row)
            if pending_output is not None and abs(pending_output - output) < no_change_threshold:
                pending_cycles += 1
            else:
                pending_output, pending_cycles = output, 1
            if pending_cycles < config.confirm_cycles:
                # Derselbe Grund wie beim Rundungsfilter oben: `last_output` muss der
                # tatsächlich angewandte Ausgang bleiben, sonst hält das Anti-Windup
                # beim nächsten Zyklus fälschlich an.
                #
                # **Der I-Anteil darf während des Wartens nicht weiter aufsummieren**
                # (Fund 2026-09-26, live beobachtet: nach dem ersten Zähler-Fix schaltete
                # der Befeuchter zwar wieder, aber mit riesigen Ausschlägen, 57–76 % statt
                # vorher 55–60 %). Ohne diese Korrektur rechnet `pid.step()` jeden Zyklus
                # normal weiter, auch wenn gar nichts verschickt wird — die Abweichung
                # summiert sich über alle zurückgehaltenen Zyklen auf, und sobald die
                # Sperre endlich löst, schlägt der aufgestaute I-Anteil mit voller Wucht
                # durch (beobachtet: `I +94.5` statt der sonst üblichen niedrigen
                # zweistelligen Werte). Derselbe Gedanke wie beim bestehenden
                # Anti-Windup (`saturated`/`not_following` in `pid.py`): keine reale
                # Aktion, kein Fortschritt des Integrators. `previous.integral` ist der
                # Stand von **vor** diesem Zyklus — solange die Sperre nicht löst, bleibt
                # er eingefroren, Zyklus für Zyklus.
                if row is not None:
                    self._pending_controller_states[row.id] = _write_controller_state(
                        replace(
                            result.state,
                            last_output=snapshot.state.output,
                            integral=previous.integral,
                        ),
                        state.now,
                        confirm=(pending_output, pending_cycles),
                    )
                return skipped(
                    Skip.NO_CHANGE,
                    f"Änderung auf {output:g} % noch nicht bestätigt "
                    f"({pending_cycles}/{config.confirm_cycles} übereinstimmende Zyklen)",
                )
            # Bestätigt: der Zähler muss jetzt ausdrücklich zurückgesetzt werden — der
            # Zustandsschreib-Aufruf oben reicht seit dem Fund vom 2026-09-26 den
            # zuletzt persistierten Stand unverändert weiter (siehe Kommentar dort), lässt
            # den Schlüssel also nicht mehr von selbst weg. Ohne diesen Reset bliebe der
            # alte, längst bestätigte Zähler stehen und ein einzelner künftiger
            # Ausreisser würde fälschlich sofort als „schon zweimal bestätigt" gelten.
            if row is not None:
                self._pending_controller_states[row.id] = _write_controller_state(
                    result.state, state.now, confirm=(None, 0)
                )

        return ProposedAction(
            device_id=device_id,
            output=output,
            power=output > 0.0,
            reason=(
                f"{rule.trigger.key} {value:g} gegen Ziel {target_range.target:g}"
                # Bei gesetzter Toleranz ist der Zielwert der Phase nicht der Punkt, gegen
                # den gerechnet wurde — beides zu nennen ist der Unterschied zwischen einer
                # Erklärung und einer Zahl, die nicht aufgeht (§2).
                + (
                    f" (geregelt auf {result.effective_target:g})"
                    if abs(result.effective_target - target_range.target) > 1e-9
                    else ""
                )
                + f" · {result.describe()}"
            ),
            automation_id=row.id if row else None,
            automation_name=rule.name,
            priority=rule.priority,
            from_output=snapshot.state.output,
            trigger_value=value,
            inputs={
                "trigger": rule.trigger.key,
                "trigger_value": value,
                "target": target_range.target,
                "phase": state.phase,
                "lights": state.lights.value,
                "pid_error": result.error,
                "pid_p": result.proportional,
                "pid_i": result.integral_term,
                "pid_d": result.derivative_term,
                "pid_saturated": result.saturated,
                # Der Digital Twin darf den statischen PID-Vorschlag innerhalb genau der
                # Grenzen anpassen, die dieser Regler bereits benutzt. Safety legt danach
                # weiterhin die Grow-Grenzen darauf (Spec §34, §52).
                "adaptive_min_output": adaptive_low,
                "adaptive_max_output": adaptive_high,
            },
        )

    def _unmet_condition(self, conditions: Conditions, state: GrowState) -> str | None:
        """Erste nicht erfüllte Bedingung, oder `None`.

        Gibt den Grund zurück, nicht nur ein Ja/Nein: „warum hat die Regel nicht
        gegriffen" ist die häufigste Frage an eine Automationsengine.
        """
        if conditions.phase is not None and conditions.phase != state.phase:
            return f"Phase ist {state.phase}, erwartet {conditions.phase}"
        if conditions.lights is not None and conditions.lights is not state.lights:
            return f"Licht ist {state.lights.value}, erwartet {conditions.lights.value}"
        if conditions.time_between is not None:
            start, end = conditions.time_between
            # Ortszeit, nicht UTC: „nur zwischen 22:00 und 06:00" ist so gemeint.
            local = state.local_time
            if not _time_between(local, start, end):
                return f"Uhrzeit {local:%H:%M} nicht in {start:%H:%M}–{end:%H:%M}"
        for label, condition in (("Trend", conditions.trend), ("Kennzahl", conditions.metric)):
            if condition is None:
                continue
            unmet = self._unmet_metric(label, condition, state)
            if unmet is not None:
                return unmet
        return None

    @staticmethod
    def _unmet_metric(label: str, condition: TrendCondition, state: GrowState) -> str | None:
        value = state.value(True, condition.key, condition.zone)
        if value is None:
            value = state.value(False, condition.key, condition.zone)
        if value is None:
            return f"{label} {condition.key} nicht verfügbar"
        if not condition.threshold.matches(value):
            return (
                f"{label} {condition.key}={value:g}, erwartet " f"{condition.threshold.describe()}"
            )
        return None

    @staticmethod
    def _target_output_raw(rule: Rule, snapshot: DeviceSnapshot, wants_on: bool) -> float:
        """Rechnet den Zielausgang aus und begrenzt ihn — **ohne** die
        "schon erreicht"-Kürzung von `_target_output`.

        Reihenfolge: Regelvorgabe → Constraints der Regel → effektive Gerätegrenzen.
        Die Safety Policy legt später ihre eigenen Grenzen darauf (§34) — das ist
        bewusst doppelt: Gerätegrenzen schützen das Gerät, die Safety Policy den Grow.

        Eigene Funktion (statt nur `_target_output` ohne die None-Kürzung), weil der
        Aufrufer bei `WP-367`s "gehaltener Ausgang" (`Skip.HELD`) den Zielwert braucht,
        auch wenn er dem aktuellen Ausgang schon entspricht.
        """
        action: Action = rule.action
        if action.power is not None:
            target = 100.0 if wants_on else 0.0
        elif action.output is not None:
            target = action.output if wants_on else 0.0
        else:
            assert action.delta is not None
            target = snapshot.state.output + action.delta

        target = rule.constraints.clamp(target)
        low, high = snapshot.effective_limits()
        # Aus ist immer 0: `min_output` gilt für den Betrieb, nicht für das Ausschalten.
        target = min(max(target, low), high) if target > 0.0 else 0.0
        return round(target, 2)

    @classmethod
    def _target_output(cls, rule: Rule, snapshot: DeviceSnapshot, wants_on: bool) -> float | None:
        """Wie `_target_output_raw`, aber `None` statt eines Werts, der dem aktuellen
        Ausgang schon entspricht.

        Ein Vorschlag, der nichts ändert, ist kein Vorschlag — er würde nur das Audit
        Log füllen. Für die Konfliktauflösung reicht das seit WP-367 nicht mehr immer
        aus (siehe `Skip.HELD`); dort wird `_target_output_raw` direkt verwendet.
        """
        target = cls._target_output_raw(rule, snapshot, wants_on)
        if abs(target - snapshot.state.output) < 0.01:
            return None
        return target

    def _is_holding(self, rule: Rule, snapshot: DeviceSnapshot, value: float) -> bool:
        """Hält diese Regel ihren Ausgang noch (`Threshold.release`)?

        **Ohne eigenen Zustand:** Das Gerät ist das Gedächtnis. Die Regel hält, wenn ihr
        Zielausgang am Gerät anliegt und der Wert noch nicht bis `release` zurückgekehrt ist.
        Nimmt ein Mensch oder eine stärkere Regel den Ausgang weg, liegt er nicht mehr an —
        die Regel lässt dann los, statt ihn gegen den Willen zurückzuholen. Ein gestuftes
        Gerät rundet den Befehl (z. B. AC-Infinity-Abluft, zehn Stufen), deshalb dieselbe
        halbe-Stufe-Toleranz wie beim PID.
        """
        threshold = rule.trigger.threshold
        if threshold is None or not threshold.holds(value):
            return False
        target = self._target_output_raw(rule, snapshot, True)
        tolerance = max(0.01, (snapshot.capabilities.output_step or 0.0) / 2.0)
        return abs(target - snapshot.state.output) <= tolerance

    @staticmethod
    def _reason(rule: Rule, value: float, secondary_value: float | None = None) -> str:
        """Begründung im Format aus Spec §2.

        Mit einer zweiten Bedingung (WP-296) stehen beide aktuellen Werte da — sonst
        liesse sich die UND-Entscheidung im Protokoll nicht nachrechnen."""
        text = f"{rule.trigger.describe()} (aktuell {value:g}"
        if secondary_value is not None:
            assert rule.trigger.secondary is not None  # sonst gäbe es keinen secondary_value
            text += f", {rule.trigger.secondary.key}={secondary_value:g}"
        return text + ")"

    # ── Konflikte ──────────────────────────────────────────────────────────────

    @staticmethod
    def _resolve_conflicts(
        candidates: list[ProposedAction],
    ) -> tuple[list[ProposedAction], list[SkippedRule]]:
        """Löst mehrere Vorschläge für dasselbe Gerät auf.

        Regel: höhere Priorität gewinnt. Bei gleicher Priorität gewinnt die **stärkere
        Anforderung**, also der größere Ausgang. Das ist die sichere Richtung: wenn
        eine Regel 70 % Abluft will und eine andere 40 %, dann gibt es einen Grund für
        die 70 % — und zu viel Lüftung kostet Energie, zu wenig kostet den Grow.

        Die Verlierer werden zurückgegeben, nicht verworfen: das Audit Log soll sagen
        können, welche Regel gewonnen hat und welche nicht (§56).
        """
        by_device: dict[str, list[ProposedAction]] = {}
        for candidate in candidates:
            by_device.setdefault(candidate.device_id, []).append(candidate)

        winners: list[ProposedAction] = []
        losers: list[SkippedRule] = []
        for device_id, group in sorted(by_device.items()):
            del device_id
            group.sort(key=lambda item: (item.priority.rank, item.output), reverse=True)
            winner = group[0]
            winners.append(winner)
            for other in group[1:]:
                losers.append(
                    SkippedRule(
                        automation_id=other.automation_id,
                        automation_name=other.automation_name,
                        skip=Skip.LOST_CONFLICT,
                        detail=(
                            f"{winner.automation_name} hat Vorrang "
                            f"({winner.priority.value}, {winner.output:g} %)"
                        ),
                    )
                )
        return winners, losers

    # ── Nachbereitung ──────────────────────────────────────────────────────────

    async def mark_triggered(self, actions: list[ProposedAction]) -> None:
        """Setzt Cooldown und Zähler der Regeln, deren Vorschlag ausgeführt wurde.

        Getrennt vom Auswerten, weil der Cooldown erst laufen darf, wenn die Aktion
        wirklich passiert ist — die Safety Policy kann sie noch blockieren (§34).
        """
        now = self._clock.now()
        for action in actions:
            if action.automation_id is None:
                continue
            row = await self._session.get(Automation, action.automation_id)
            if row is None:
                continue
            rule = rule_from_row(row)
            if rule.action.role is None:
                row.last_triggered_at = now
            else:
                # Eigener Zeitpunkt je Gerät (WP-267) — siehe `_last_triggered_for()`.
                payload = dict(row.controller_state or {})
                cooldowns = dict(payload.get("device_cooldowns") or {})
                cooldowns[action.device_id] = now.isoformat()
                row.controller_state = {**payload, "device_cooldowns": cooldowns}
            row.trigger_count += 1
