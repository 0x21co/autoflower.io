"""Regel-Backtest (WP-474): echte Messwerte gegen einen Regelsatz nachrechnen.

Zwei Dinge werden hier belegt: dass die Wiedergabe fachlich dasselbe Ergebnis
liefert wie die echte `RuleEngine` (kein zweiter, abweichender Nachbau), und dass
sie **strukturell** nicht zur Hardware kann — kein Import von `automation.gateway`,
`automation.safety` oder einem `drivers`-Paket im Modul.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

from automation.backtest import Tick, replay
from automation.rules import (
    Action,
    Constraints,
    Hysteresis,
    Priority,
    Rule,
    Threshold,
    Trigger,
)
from devices.models import ControlMode, Device, DeviceRole
from sensors.metrics import TargetRange

NOW = datetime(2026, 9, 21, 8, 0, tzinfo=UTC)


def _exhaust(min_switch_interval_s: int = 0) -> Device:
    return Device(
        id="exhaust-main",
        name="Abluft",
        type="exhaust",
        role=DeviceRole.EXHAUST,
        control_mode=ControlMode.PERCENT,
        min_output=0.0,
        max_output=100.0,
        min_switch_interval_s=min_switch_interval_s,
        driver_type="ac_infinity",
        grow_id="grow-1",
        zone_id=None,
        enabled=True,
        excluded_from_automation=False,
        driver_config={},
        capabilities={},
    )


def _humidifier(min_switch_interval_s: int = 0) -> Device:
    return Device(
        id="humidifier-main",
        name="Luftbefeuchter",
        type="humidifier",
        role=DeviceRole.HUMIDIFIER,
        control_mode=ControlMode.ON_OFF,
        min_output=0.0,
        max_output=100.0,
        min_switch_interval_s=min_switch_interval_s,
        driver_type="shelly",
        grow_id="grow-1",
        zone_id=None,
        enabled=True,
        excluded_from_automation=False,
        driver_config={},
        capabilities={},
    )


def _boost_rule() -> Rule:
    return Rule(
        name="ai:exhaust-main:feuchte",
        trigger=Trigger(key="humidity", threshold=Threshold(above=70.0, release=67.0)),
        action=Action(device="exhaust-main", output=90.0),
        constraints=Constraints(max_output=100.0),
        priority=Priority.HIGH,
    )


def _humidifier_rule() -> Rule:
    return Rule(
        name="ai:humidifier-main:feuchte",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=55.0, off_above=60.0)),
        action=Action(device="humidifier-main", power=True),
        priority=Priority.HIGH,
    )


def _ticks(values: list[float], *, start: datetime = NOW, step_s: int = 60) -> list[Tick]:
    return [
        Tick(at=start + timedelta(seconds=i * step_s), sensors={("humidity", ""): value})
        for i, value in enumerate(values)
    ]


TARGETS: dict[str, TargetRange] = {"humidity": TargetRange(minimum=55.0, target=60.0, maximum=70.0)}


def test_a_humidity_spike_is_recorded_as_an_exhaust_boost() -> None:
    """Genau der Vorfall aus dem Live-Vergleich mit AC Infinity: Feuchte über dem
    Band lässt die Abluft im Nachspielen auf den Boost-Ausgang springen."""
    events = replay(
        rules=[_boost_rule()],
        devices=[_exhaust()],
        ticks=_ticks([65.0, 65.0, 72.0, 72.0, 65.0]),
        grow_id="grow-1",
        phase_name="vegetative",
        targets=TARGETS,
    )
    assert [round(e.output) for e in events] == [90]
    assert events[0].from_output == 0.0
    assert events[0].device_id == "exhaust-main"


def test_no_change_produces_no_event() -> None:
    """Eine Reihe unter der Schwelle erzeugt keine Ereignisse — die Auswertung
    filtert `asserted_only` wie die echte Engine."""
    events = replay(
        rules=[_boost_rule()],
        devices=[_exhaust()],
        ticks=_ticks([60.0, 61.0, 62.0, 61.0]),
        grow_id="grow-1",
        phase_name="vegetative",
        targets=TARGETS,
    )
    assert events == []


def test_the_relay_protection_lock_suppresses_a_too_early_flip() -> None:
    """`min_switch_interval_s` (WP-444/460/472) gilt auch in der Wiedergabe: ein
    zweiter Ein/Aus-Wechsel innerhalb der Sperrzeit wird unterdrückt, genau wie ihn
    die Safety Policy im echten Betrieb blockiert hätte.

    Zeitplan: an (t=0, frei) — aus (t=650s, mehr als 600s seit dem letzten
    Wechsel, frei) — an (t=660s, nur 10s später, **gesperrt**) — an (t=1300s,
    wieder mehr als 600s seit dem letzten *wirksamen* Wechsel bei 650s, frei).
    """
    ticks = [
        Tick(at=NOW, sensors={("humidity", ""): 50.0}),  # an, frei
        Tick(at=NOW + timedelta(seconds=650), sensors={("humidity", ""): 65.0}),  # aus, frei
        Tick(at=NOW + timedelta(seconds=660), sensors={("humidity", ""): 50.0}),  # an, gesperrt
        Tick(at=NOW + timedelta(seconds=1300), sensors={("humidity", ""): 50.0}),  # an, frei
    ]
    events = replay(
        rules=[_humidifier_rule()],
        devices=[_humidifier(min_switch_interval_s=600)],
        ticks=ticks,
        grow_id="grow-1",
        phase_name="vegetative",
        targets=TARGETS,
    )
    switches = [e.power for e in events]
    assert switches == [
        True,
        False,
        True,
    ], f"erwartet an/aus/an mit dem gesperrten zweiten 'an' unterdrückt, bekommen: {switches}"


def test_the_module_never_imports_a_path_to_hardware() -> None:
    """Strukturelle Garantie: dieses Modul kann nichts schalten, weil es die Pakete,
    die dazu noetig waeren, nicht einmal importiert (ADR-0004)."""
    source = Path(__file__).parent.parent.joinpath("automation", "backtest.py").read_text()
    tree = ast.parse(source)
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)

    forbidden = {"automation.gateway", "automation.safety", "drivers"}
    hit = {
        module
        for module in imported_modules
        if module in forbidden or module.startswith("drivers.")
    }
    assert not hit, f"backtest.py importiert einen Pfad zur Hardware: {hit}"
