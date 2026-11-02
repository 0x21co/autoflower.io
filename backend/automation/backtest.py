"""Regel-Backtest: den synthetisierten Regelsatz gegen echte historische Messwerte
nachrechnen (WP-474).

**Anlass.** Der Betreiber vergleicht das Verhalten der Klima-Automatik mit einem
Referenzgerät (AC Infinity) an derselben Box und will nachvollziehen, was unser
Regelsatz bei einem tatsächlich gemessenen Temperatur-/Feuchteverlauf getan hätte —
ohne dafür die Anlage laufen zu lassen oder ein Ergebnis zu raten.

**Reine Rechnung, kein zweiter Schaltpfad.** Dieses Modul importiert nirgends
`automation.gateway`, `automation.safety` oder ein `drivers`-Paket. Es kann nichts
schalten — auch nicht durch einen Programmfehler. Es ist die exakt gleiche Auswertung
wie im echten Betrieb: `_replay_state` ruft `automation.engine.RuleEngine.evaluate_rules`
auf, dieselbe Methode, die der Scheduler jeden Zyklus aufruft (siehe deren Docstring:
"ohne Datenbank, ohne Hardware"). Nur was mit dem Ergebnis passiert, unterscheidet sich:
statt zum Actuation Gateway zu gehen, wird es hier nur gezählt/aufgezeichnet.

**Was das beantwortet, und was nicht.** Die Messwerte je Zeitschritt sind real
gemessen — sie stammen von der tatsächlich gelaufenen Anlage. Die "Wirkung" eines hier
vorgeschlagenen Ausgangs ist dagegen hypothetisch: der nächste Zeitschritt verwendet
weiterhin den echten, gemessenen Verlauf, nicht einen von dieser Funktion beeinflussten.
Das ist eine bewusste Vereinfachung gegenüber einer physikalischen Simulation
(`backend/simulation/`): sie beantwortet "was hätte unser Regelsatz bei diesem
gemessenen Klimaverlauf vorgeschlagen", nicht "wie hätte sich das Klima entwickelt,
wenn unser Regelsatz tatsächlich gefahren hätte". Für den Vergleich "Stufenverteilung
unseres Regelsatzes gegen ein Referenzgerät an derselben Box" ist genau das die
richtige Frage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from automation.engine import GrowState, RuleEngine
from automation.rules import LightState, Rule
from devices.manager import DeviceSnapshot
from devices.models import Device
from devices.schemas import DeviceCapabilities, DeviceHealth
from devices.schemas import DeviceState as DeviceStateSchema
from sensors.metrics import TargetRange


@dataclass(frozen=True)
class Tick:
    """Ein Zeitschritt: Zeitpunkt und die dabei gemessenen Werte.

    `sensors` folgt demselben Schlüssel wie `GrowState.sensors`:
    (Messgrösse, Zonen-Schlüssel) → Wert, Zone `""` für "ohne Zone" — das ist der
    Normalfall auf einer Anlage ohne mehrere Zonen je Messgrösse.
    """

    at: datetime
    sensors: dict[tuple[str, str], float]

    lights: LightState | None = None
    """Lichtzustand zu diesem Zeitpunkt. `None` heisst „unbekannt" — dann gilt der Wert,
    den `replay()` als Vorgabe bekommen hat.

    **Je Tick und nicht einmal für den ganzen Lauf**, weil ein Wiedergabe-Fenster einen
    Lichtwechsel enthalten kann: Regeln mit `conditions.lights` (der Nachtwächter der
    Temperaturregelung, `synthesis._night_guard`) und die Nacht-Zielwerte einer Phase
    greifen sonst im falschen Abschnitt oder gar nicht.
    """


@dataclass(frozen=True)
class SimulatedAction:
    """Ein Zeitpunkt, an dem der Regelsatz eine **echte** Änderung vorgeschlagen hätte.

    Nur Änderungen — `RuleEngine.evaluate_rules` filtert bereits `asserted_only`-Treffer
    heraus (ein Vorschlag, der nur den schon geltenden Ausgang bestätigt, ist kein
    Ereignis). Damit ist die Liste direkt vergleichbar mit echten Audit-Einträgen.
    """

    at: datetime
    device_id: str
    device_name: str
    from_output: float
    output: float
    power: bool
    automation_name: str
    reason: str


@dataclass
class _ShadowRow:
    """Reglerzustand einer einzelnen Regel über die ganze Wiedergabe hinweg.

    Ersetzt die echte `Automation`-Zeile: dieselben Felder, die
    `automation.engine.RuleEngine` liest und schreibt (`controller_state`,
    `last_triggered_at`, `id`), nur nie in einer Datenbank — die Zustandsführung
    lebt für die Dauer eines Backtest-Laufs ausschliesslich im Prozessspeicher.
    """

    id: str
    name: str
    enabled: bool = True
    controller_state: dict[str, object] = field(default_factory=dict)
    last_triggered_at: datetime | None = None
    trigger_count: int = 0


def _snapshot(device: Device, output: float, power: bool) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id=device.id,
        name=device.name,
        type=device.type,
        driver_type=device.driver_type,
        grow_id=device.grow_id,
        zone_id=device.zone_id,
        enabled=True,
        state=DeviceStateSchema(power=power, output=output),
        capabilities=DeviceCapabilities(),
        health=DeviceHealth(),
        min_output=device.min_output,
        max_output=device.max_output,
        role=device.role,
    )


def _mark_triggered(row: _ShadowRow, rule: Rule, device_id: str, now: datetime) -> None:
    """Setzt Cooldown/Zähler nach — dieselbe Regel wie `RuleEngine.mark_triggered`,
    nur synchron und ohne Datenbank (siehe dortigen Docstring, WP-267 für den
    Rollen-Fall)."""
    if rule.action.role is None:
        row.last_triggered_at = now
    else:
        raw_cooldowns = row.controller_state.get("device_cooldowns")
        cooldowns: dict[str, str] = dict(raw_cooldowns) if isinstance(raw_cooldowns, dict) else {}
        cooldowns[device_id] = now.isoformat()
        row.controller_state = {**row.controller_state, "device_cooldowns": cooldowns}
    row.trigger_count += 1


def replay(
    *,
    rules: list[Rule],
    devices: list[Device],
    ticks: list[Tick],
    grow_id: str,
    phase_name: str,
    targets: dict[str, TargetRange],
    lights: LightState = LightState.OFF,
) -> list[SimulatedAction]:
    """Spielt einen Regelsatz gegen eine Reihe historischer Messwerte durch.

    Reglerzustand (PID-Integral, Hysterese-Ein/Aus-Zustand, Cooldown) läuft über alle
    Ticks in-memory weiter, exakt wie im echten Scheduler-Takt — nur ohne
    Datenbank/Gateway. `ticks` muss aufsteigend sortiert sein.
    """
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]

    shadow_rows = {
        rule.name: _ShadowRow(id=f"shadow:{rule.name}", name=rule.name) for rule in rules
    }
    rows_by_automation_id = {row.id: row for row in shadow_rows.values()}
    rules_by_name = {rule.name: rule for rule in rules}

    snapshots: dict[str, DeviceSnapshot] = {
        device.id: _snapshot(device, output=device.min_output, power=False) for device in devices
    }
    device_names = {device.id: device.name for device in devices}
    device_by_id = {device.id: device for device in devices}
    last_switch_at: dict[str, datetime] = {}

    events: list[SimulatedAction] = []
    for tick in ticks:
        state = GrowState(
            now=tick.at,
            sensors=tick.sensors,
            metrics={},
            devices=snapshots,
            grow_id=grow_id,
            phase=phase_name,
            lights=tick.lights if tick.lights is not None else lights,
            targets=targets,
        )
        pairs = [(shadow_rows[rule.name], rule) for rule in rules]
        result = engine.evaluate_rules(pairs, state)  # type: ignore[arg-type]

        for action in result.actions:
            snapshot = snapshots.get(action.device_id)
            device = device_by_id.get(action.device_id)
            if snapshot is None or device is None:
                continue

            # Relais-Schutzsperre nachbilden (`automation.safety._check_switch_interval`):
            # ein echter Ein/Aus-Wechsel wird geblockt, wenn das Gerät seit weniger als
            # `min_switch_interval_s` zuletzt geschaltet hat. Ein reiner Wertwechsel
            # (Prozentgerät) ist davon nicht betroffen (siehe dortiger Docstring).
            if device.control_mode.value == "on_off" and snapshot.state.is_on != action.power:
                last = last_switch_at.get(action.device_id)
                if (
                    last is not None
                    and device.min_switch_interval_s > 0
                    and (tick.at - last).total_seconds() < device.min_switch_interval_s
                ):
                    continue
                last_switch_at[action.device_id] = tick.at

            events.append(
                SimulatedAction(
                    at=tick.at,
                    device_id=action.device_id,
                    device_name=device_names.get(action.device_id, action.device_id),
                    from_output=snapshot.state.output,
                    output=action.output,
                    power=action.power,
                    automation_name=action.automation_name,
                    reason=action.reason,
                )
            )
            snapshots[action.device_id] = _snapshot(
                next(d for d in devices if d.id == action.device_id),
                output=action.output,
                power=action.power,
            )
            row = rows_by_automation_id.get(action.automation_id or "")
            rule = rules_by_name.get(action.automation_name)
            if row is not None and rule is not None:
                _mark_triggered(row, rule, action.device_id, tick.at)

    return events


__all__ = ["SimulatedAction", "Tick", "replay"]
