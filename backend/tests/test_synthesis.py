"""Regelsynthese aus Phase, Rollen und Geräten (WP-084, Spec §12, §17–§20).

Tabellentests gegen eine **reine Funktion** — keine Datenbank, keine Uhr. Das ist der
Zweck des Zuschnitts: dieselbe Phase am selben Tag mit denselben Geräten muss immer
denselben Regelsatz ergeben, sonst wäre der AI-Modus nicht mehr nachrechenbar (§17).
"""

from __future__ import annotations

from datetime import time
from typing import Any

import pytest

from automation.pid import Direction
from automation.rules import Priority, Source
from automation.synthesis import (
    DEFAULT_LEAF_OFFSET_K,
    SynthesisConfig,
    humidity_band_for_vpd,
    humidity_for_vpd,
    synthesize,
    temperature_band_for_vpd,
)
from core.psychrometrics import leaf_vpd, vpd
from devices.models import ControlMode, Device, DeviceRole

# ── Hilfsmittel ─────────────────────────────────────────────────────────────────


def _device(
    device_id: str, role: DeviceRole, mode: ControlMode = ControlMode.PERCENT, **over: Any
) -> Device:
    return Device(
        id=device_id,
        name=device_id,
        type="irgendwas",
        role=role,
        driver_type="simulation",
        control_mode=mode,
        min_output=over.pop("min_output", 0.0),
        max_output=over.pop("max_output", 100.0),
        **over,
    )


FLOWER_TARGETS: dict[str, Any] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    "temperature_night": {"min": 19.0, "target": 21.0, "max": 23.0},
    "humidity": {"min": 45.0, "target": 52.0, "max": 60.0},
    "vpd": {"min": 1.2, "target": 1.3, "max": 1.4},
}

LIGHT_12_12 = {"on": "08:00", "off": "20:00", "ramp_min": 15}


def _synth(devices: dict[DeviceRole, list[Device]], **over: Any) -> Any:
    kwargs: dict[str, Any] = {
        "phase_name": "Blüte",
        "targets": FLOWER_TARGETS,
        "ramps": {},
        "light_schedule": LIGHT_12_12,
        "day": 0,
        "devices": devices,
    }
    kwargs.update(over)
    return synthesize(**kwargs)


def _by_name(result: Any) -> dict[str, Any]:
    return {rule.name: rule for rule in result.rules}


# ── VPD-Umkehrung ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("vpd_target", [0.6, 1.0, 1.4, 1.8])
def test_the_inversion_is_the_inverse_of_the_vpd_formula(vpd_target: float) -> None:
    """Die Formel wird **umgestellt, nicht neu erfunden** — sonst laufen zwei Fassungen
    derselben Rechnung auseinander. Dieser Test ist der Beleg dafür."""
    air, leaf = 24.0, 22.0
    humidity = humidity_for_vpd(vpd_target, air, leaf)
    assert leaf_vpd(air, humidity, leaf) == pytest.approx(vpd_target, abs=1e-9)


def test_an_unreachable_vpd_target_gives_the_edge_not_a_negative_humidity() -> None:
    """Ein VPD-Ziel, das nur mit übersättigter Luft erreichbar wäre, ergibt keinen
    negativen Sollwert."""
    assert humidity_for_vpd(9.0, 24.0, 22.0) == 0.0
    assert humidity_for_vpd(0.0, 24.0, 30.0) == 100.0


# ── Die Kaskade ─────────────────────────────────────────────────────────────────


def test_the_humidity_band_comes_from_the_vpd_target() -> None:
    notes: list[str] = []
    band = humidity_band_for_vpd(FLOWER_TARGETS, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert notes == []
    assert 45.0 <= band.minimum < band.maximum <= 60.0
    assert "VPD" in band.origin
    assert f"{band.minimum:.0f}–{band.maximum:.0f} %" in band.origin


def test_the_vpd_target_is_the_air_vpd_the_alert_measures() -> None:
    """**WP-445, Befund site-001:** Regelung hielt ~62 % Feuchte für „VPD 0,85", die Warnung
    rechnete dieselben 62 % bei 25 °C als 1,2 kPa (zu trocken). Beide müssen dieselbe Grösse
    meinen: die Luft-VPD."""
    targets = {
        "temperature": {"min": 22.0, "target": 25.0, "max": 26.0},
        "humidity": {"min": 58.0, "target": 65.0, "max": 75.0},
        "vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    band = humidity_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert vpd(25.0, band.minimum) == pytest.approx(1.0, abs=0.01)
    assert vpd(25.0, band.target) == pytest.approx(0.85, abs=0.01)
    assert band.minimum > 65.0, "62 % (altes Band) hätte 1,2 kPa Luft-VPD"


def test_an_explicit_leaf_vpd_target_still_uses_the_leaf_offset() -> None:
    targets = {
        "temperature": {"min": 22.0, "target": 25.0, "max": 26.0},
        "humidity": {"min": 40.0, "target": 60.0, "max": 80.0},
        "leaf_vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    band = humidity_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert leaf_vpd(25.0, band.target, 23.0) == pytest.approx(0.85, abs=0.01)


def test_the_phase_band_wins_over_the_vpd_band() -> None:
    """**Die Randbedingung gewinnt.**

    70 % in der späten Blüte sind ein Schimmelrisiko, auch wenn die VPD bei der gerade
    herrschenden Temperatur rechnerisch passt.
    """
    targets = {
        "temperature": {"min": 20.0, "target": 24.0, "max": 27.0},
        "humidity": {"min": 40.0, "target": 45.0, "max": 50.0},
        "vpd": {"min": 0.4, "target": 0.6, "max": 0.8},  # verlangt sehr feuchte Luft
    }
    notes: list[str] = []
    band = humidity_band_for_vpd(targets, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert band.maximum <= 50.0, "das Band der Phase begrenzt nach oben"


def test_an_empty_intersection_is_reported_and_not_invented() -> None:
    """**Ist der Schnitt leer, wird nicht geraten.**

    Ein Regler, der sich hier einen Zwischenwert ausdenkt, produziert eine Zahl, die
    niemand erklären kann.
    """
    targets = {
        "temperature": {"min": 20.0, "target": 24.0, "max": 27.0},
        "humidity": {"min": 40.0, "target": 45.0, "max": 50.0},
        "vpd": {"min": 0.1, "target": 0.15, "max": 0.2},  # braucht ~90 % rF
    }
    notes: list[str] = []
    band = humidity_band_for_vpd(targets, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert (band.minimum, band.maximum) == (40.0, 50.0), "es gilt das Band der Phase"
    assert notes and "unvereinbar" in notes[0]


def test_without_a_vpd_target_the_phase_band_is_used_unchanged() -> None:
    targets = {"humidity": {"min": 45.0, "target": 52.0, "max": 60.0}}
    band = humidity_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert (band.minimum, band.target, band.maximum) == (45.0, 52.0, 60.0)


# ── Die Kaskade, spiegelbildlich: Temperatur aus VPD (WP-497) ────────────────────


def test_the_temperature_band_comes_from_the_vpd_target() -> None:
    """Spiegelbild zu `test_the_humidity_band_comes_from_the_vpd_target`: hier ist die
    Feuchte der feste Anker, die Temperatur wird hergeleitet."""
    notes: list[str] = []
    band = temperature_band_for_vpd(FLOWER_TARGETS, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert notes == []
    assert 22.0 <= band.minimum < band.maximum <= 27.0
    assert "VPD" in band.origin


def test_the_temperature_target_is_the_air_vpd_the_alert_measures() -> None:
    """Spiegelbild zu `test_the_vpd_target_is_the_air_vpd_the_alert_measures`: derselbe
    Anspruch gilt auch hier — Regelung und Warnung müssen dieselbe VPD-Grösse meinen."""
    targets = {
        "temperature": {"min": 10.0, "target": 18.0, "max": 30.0},
        "humidity": {"min": 55.0, "target": 63.0, "max": 75.0},
        "vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    band = temperature_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert vpd(band.minimum, 63.0) == pytest.approx(0.7, abs=0.01)
    assert vpd(band.maximum, 63.0) == pytest.approx(1.0, abs=0.01)
    assert vpd(band.target, 63.0) == pytest.approx(0.85, abs=0.01)


def test_temperature_an_explicit_leaf_vpd_target_still_uses_the_leaf_offset() -> None:
    targets = {
        "temperature": {"min": 18.0, "target": 24.0, "max": 30.0},
        "humidity": {"min": 40.0, "target": 60.0, "max": 80.0},
        "leaf_vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    band = temperature_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert leaf_vpd(band.target, 60.0, band.target - 2.0) == pytest.approx(0.85, abs=0.01)


def test_the_phase_temperature_band_wins_over_the_vpd_band() -> None:
    """**Die Randbedingung gewinnt** — spiegelbildlich zur Feuchte: ein VPD-Ziel, das eine
    Temperatur ausserhalb des von der Phase erlaubten Bands verlangen würde, darf die
    Pflanze nicht Hitzestress oder Kälteschock aussetzen."""
    targets = {
        "temperature": {"min": 20.0, "target": 22.0, "max": 23.0},
        "humidity": {"min": 40.0, "target": 45.0, "max": 50.0},
        "vpd": {"min": 1.5, "target": 1.8, "max": 2.2},  # verlangt sehr hohe Temperatur
    }
    notes: list[str] = []
    band = temperature_band_for_vpd(targets, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert band.maximum <= 23.0, "das Band der Phase begrenzt nach oben"


def test_an_empty_temperature_intersection_is_reported_and_not_invented() -> None:
    targets = {
        "temperature": {"min": 20.0, "target": 24.0, "max": 27.0},
        "humidity": {"min": 40.0, "target": 45.0, "max": 50.0},
        "vpd": {"min": 3.0, "target": 3.2, "max": 3.5},  # verlangt Temperaturen über 30 °C
    }
    notes: list[str] = []
    band = temperature_band_for_vpd(targets, leaf_offset_k=2.0, notes=notes)
    assert band is not None
    assert (band.minimum, band.maximum) == (20.0, 27.0), "es gilt das Band der Phase"
    assert notes and "unvereinbar" in notes[0]


def test_without_a_vpd_target_the_phase_temperature_band_is_used_unchanged() -> None:
    targets = {"temperature": {"min": 20.0, "target": 24.0, "max": 27.0}}
    band = temperature_band_for_vpd(targets, leaf_offset_k=2.0, notes=[])
    assert band is not None
    assert (band.minimum, band.target, band.maximum) == (20.0, 24.0, 27.0)


def test_vpd_all_actuators_derives_both_bands_from_the_same_vpd_target() -> None:
    """Integrationstest: `leading_metric="vpd_all_actuators"` lässt sowohl die Heizung als
    auch den Befeuchter auf ein aus VPD hergeleitetes Band regeln, nicht auf das rohe
    Phasenband — und beide Seiten bleiben unabhängig lösbar (kein Zirkelschluss, siehe
    `temperature_band_for_vpd`-Docstring)."""
    devices = {
        DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER)],
        DeviceRole.HUMIDIFIER: [_device("befeuchter", DeviceRole.HUMIDIFIER)],
    }
    plain = _synth(devices, config=SynthesisConfig(leading_metric="temperature+humidity"))
    vpd_all = _synth(devices, config=SynthesisConfig(leading_metric="vpd_all_actuators"))

    plain_heater = _by_name(plain)["ai:heizung:temperatur"]
    vpd_heater = _by_name(vpd_all)["ai:heizung:temperatur"]
    assert plain_heater.action.pid.tolerance == vpd_heater.action.pid.tolerance
    assert "VPD" in vpd_heater.description
    assert "VPD" not in plain_heater.description

    plain_humidifier = _by_name(plain)["ai:befeuchter:feuchte"]
    vpd_humidifier = _by_name(vpd_all)["ai:befeuchter:feuchte"]
    assert "VPD" in vpd_humidifier.description
    assert "VPD" not in plain_humidifier.description, (
        "'temperature+humidity' regelt die Feuchte auf das rohe Phasenband, ohne VPD-Bezug — "
        "'vpd_all_actuators' zieht wie 'vpd' auch die Feuchteseite aus VPD her"
    )


# ── Determinismus ───────────────────────────────────────────────────────────────


def test_the_same_input_gives_the_same_rule_set() -> None:
    """§17: dieselben Eingangswerte ergeben immer dieselbe Entscheidung."""
    devices = {
        DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)],
        DeviceRole.CIRCULATION: [_device("umluft", DeviceRole.CIRCULATION)],
        DeviceRole.LIGHT: [_device("licht", DeviceRole.LIGHT)],
    }
    first = [rule.describe() for rule in _synth(devices).rules]
    second = [rule.describe() for rule in _synth(devices).rules]
    assert first == second


# ── Licht ───────────────────────────────────────────────────────────────────────


def test_the_light_follows_the_phase_plan() -> None:
    result = _synth({DeviceRole.LIGHT: [_device("licht", DeviceRole.LIGHT)]})
    rule = _by_name(result)["ai:licht:plan"]
    assert rule.trigger.source is Source.CLOCK
    assert rule.action.light is not None
    assert rule.cooldown_s == 0, "ein Cooldown würde die Rampe in Stufen zerlegen"


def test_a_phase_without_a_light_plan_turns_the_light_off() -> None:
    """**Nicht „unverändert lassen".**

    Bliebe das Licht beim Wechsel in die Trocknung an, würde die Ernte gebleicht — und
    der Fehler fiele erst am Ergebnis auf.
    """
    result = _synth({DeviceRole.LIGHT: [_device("licht", DeviceRole.LIGHT)]}, light_schedule={})
    rule = _by_name(result)["ai:licht:dunkel"]
    assert rule.action.output == 0.0
    assert rule.priority is Priority.HIGH


# ── Grundlast ───────────────────────────────────────────────────────────────────


def test_circulation_runs_as_a_base_load_with_low_priority() -> None:
    """Sie regelt nichts — sie hält die Grenzschicht am Blatt in Bewegung.

    Niedrige Priorität, damit eine Feuchte- oder Temperaturregel auf demselben Gerät
    gewinnt.
    """
    result = _synth({DeviceRole.CIRCULATION: [_device("umluft", DeviceRole.CIRCULATION)]})
    rule = _by_name(result)["ai:umluft:grundlast"]
    assert rule.action.output == 40.0
    assert rule.priority is Priority.LOW
    assert rule.trigger.continuous


def test_the_base_load_respects_the_device_limits() -> None:
    result = _synth(
        {DeviceRole.CIRCULATION: [_device("umluft", DeviceRole.CIRCULATION, min_output=60.0)]}
    )
    assert _by_name(result)["ai:umluft:grundlast"].action.output == 60.0


def test_an_on_off_circulation_device_gets_power_not_a_percent() -> None:
    """Live-Vorfall `site-001` (2026-09-18): ein Relais als Umluft-Rolle bekam eine
    sinnlose `output: 40.0`-Regel — ein Ein/Aus-Gerät kennt kein „40 %"."""
    result = _synth(
        {
            DeviceRole.CIRCULATION: [
                _device("umluft", DeviceRole.CIRCULATION, mode=ControlMode.ON_OFF)
            ]
        }
    )
    rule = _by_name(result)["ai:umluft:grundlast"]
    assert rule.action.output is None
    assert rule.action.power is True
    assert rule.priority is Priority.LOW
    # Spec §19: eine schaltende Aktion (power) braucht eine Hysterese oder ein
    # Fenster, kein blosses `continuous` — siehe ALL_DAY_WINDOW.
    assert rule.trigger.window == (time(0, 0), time(23, 59, 59))


def test_an_on_off_intake_device_gets_power_not_a_percent() -> None:
    result = _synth(
        {DeviceRole.INTAKE: [_device("zuluft", DeviceRole.INTAKE, mode=ControlMode.ON_OFF)]}
    )
    rule = _by_name(result)["ai:zuluft:grundlast"]
    assert rule.action.power is True


# ── Temperatur ──────────────────────────────────────────────────────────────────


def test_a_dimmable_exhaust_gets_a_pid_that_lowers_the_temperature() -> None:
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    rule = _by_name(result)["ai:abluft:temperatur"]
    assert rule.action.pid is not None
    assert rule.action.pid.direction is Direction.INVERSE
    assert rule.cooldown_s == 0


def test_the_pid_does_not_carry_the_setpoint() -> None:
    """**Der Sollwert kommt aus der Phase, nicht aus der Regel** (§12).

    Stünde er in der Regel, gäbe es ihn zweimal — und beim nächsten Phasenwechsel
    stimmte eine der beiden Fassungen nicht mehr.
    """
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    dumped = _by_name(result)["ai:abluft:temperatur"].action.pid.model_dump()
    assert "target" not in dumped and "setpoint" not in dumped


def test_the_pid_gets_a_tolerance_band() -> None:
    """Ohne Toleranz regelt der PID auf den Zielpunkt und fährt auf Anschlag, sobald der
    physikalisch nicht erreichbar ist (WP-466)."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    pid = _by_name(result)["ai:abluft:temperatur"].action.pid
    assert pid is not None
    assert pid.tolerance == 0.3
    assert pid.effective_target(25.0) == pytest.approx(25.3), "kühlen: obere Kante"


def test_the_exhaust_gets_a_base_load_as_a_constraint_not_a_pid_minimum() -> None:
    """WP-469: Grundlast über `Constraints.min_output`, nicht über `PidConfig.minimum` —
    sonst meldete WP-467s Wächter „Ziel unerreichbar", sobald der Regler komfortabel
    unter die Grundlast will (siehe `SynthesisConfig.exhaust_base_output`)."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    rule = _by_name(result)["ai:abluft:temperatur"]
    assert rule.constraints.min_output == 40.0
    assert rule.action.pid is not None
    assert rule.action.pid.minimum == 0.0
    assert "Grundlast 40" in (rule.description or "")


def test_the_exhaust_base_load_respects_a_higher_device_floor() -> None:
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, min_output=50.0)]})
    rule = _by_name(result)["ai:abluft:temperatur"]
    assert rule.constraints.min_output == 50.0


def test_the_exhaust_base_load_is_configurable() -> None:
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]},
        config=SynthesisConfig(exhaust_base_output=0.0),
    )
    rule = _by_name(result)["ai:abluft:temperatur"]
    assert rule.constraints.min_output == 0.0


def test_the_exhaust_temperature_pid_gives_up_on_an_ineffective_output() -> None:
    """WP-538: nach einer halben Stunde ohne Besserung bei ≥ 80 % hält die Abluft 50 %."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    pid = _by_name(result)["ai:abluft:temperatur"].action.pid
    assert pid is not None
    assert (pid.futile_after_s, pid.futile_trigger_output, pid.futile_output) == (
        1800.0,
        80.0,
        50.0,
    )


def test_the_futile_hold_can_be_switched_off() -> None:
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]},
        config=SynthesisConfig(temperature_futile_after_s=0.0),
    )
    pid = _by_name(result)["ai:abluft:temperatur"].action.pid
    assert pid is not None and pid.futile_after_s == 0.0


def test_a_heater_never_gets_the_futile_hold() -> None:
    result = _synth({DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER)]})
    pid = _by_name(result)["ai:heizung:temperatur"].action.pid
    assert pid is not None and pid.futile_after_s == 0.0


def test_an_exhaust_with_a_high_floor_keeps_the_rule_valid_without_the_hold() -> None:
    """Das Halten (50 %) läge unter dem Mindestausgang — dann bleibt es aus, statt die
    Regelerzeugung an einer ungültigen Kombination scheitern zu lassen."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, min_output=85.0)]})
    pid = _by_name(result)["ai:abluft:temperatur"].action.pid
    assert pid is not None and pid.futile_after_s == 0.0


def test_a_heater_and_cooler_get_no_base_load() -> None:
    """Die Grundlast gilt der Luftbewegung/dem Luftaustausch der Abluft — eine Heizung
    oder ein Klimagerät haben diese Aufgabe nicht."""
    result = _synth(
        {
            DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER)],
            DeviceRole.COOLER: [_device("klima", DeviceRole.COOLER)],
        }
    )
    rules = _by_name(result)
    assert rules["ai:heizung:temperatur"].constraints.min_output is None
    assert rules["ai:klima:temperatur"].constraints.min_output is None


def test_the_tolerance_is_configurable_per_installation() -> None:
    """§6: kein Zielwert und keine Grenze steht als Konstante im Regelcode."""
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]},
        config=SynthesisConfig(temperature_tolerance=0.8),
    )
    pid = _by_name(result)["ai:abluft:temperatur"].action.pid
    assert pid is not None
    assert pid.tolerance == 0.8


def test_a_switching_heater_gets_a_hysteresis_from_the_band() -> None:
    """Das Gerät geht am **Rand** an und am **Zielwert** aus."""
    result = _synth(
        {DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)]}
    )
    rule = _by_name(result)["ai:heizung:temperatur"]
    assert rule.trigger.hysteresis is not None
    assert rule.trigger.hysteresis.on_below == 22.0
    assert rule.trigger.hysteresis.off_above == 24.0


def test_a_band_too_narrow_for_a_hysteresis_is_refused_not_bent() -> None:
    """Eine zurechtgebogene Hysterese erfüllt §19 formal und flattert praktisch.

    Ein Band von 0,4 K lässt sich nicht durch Verschieben retten: die Ausschaltschwelle
    läge dann ausserhalb des Bands, und das Gerät führe über das Ziel hinaus.
    """
    targets = {"temperature": {"min": 23.8, "target": 24.0, "max": 24.2}}
    result = _synth(
        {DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)]},
        targets=targets,
    )
    assert "ai:heizung:temperatur" not in _by_name(result)
    assert result.skipped and "schmaler als der Mindestabstand" in result.skipped[0][1]


def test_a_target_too_close_to_the_edge_is_pushed_away_and_reported() -> None:
    """**Der zweite Fund aus dem Durchlauf über die mitgelieferten Templates.**

    In der Blüte schneidet die VPD-Kaskade ein Feuchteband von 45–48 % und setzt den
    Zielwert auf 45,04 % — vier Hundertstel über der Einschaltschwelle. Formal zwei
    Schwellen, praktisch die eine, die §19 verbietet.

    Der Zielwert wird weggeschoben, **und das wird gemeldet**: die Regel tut dann etwas
    anderes, als im Template steht, und wer sie später erklären soll, braucht die Zeile.
    """
    targets = {"temperature": {"min": 22.0, "target": 22.2, "max": 27.0}}
    result = _synth(
        {DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)]},
        targets=targets,
    )
    hysteresis = _by_name(result)["ai:heizung:temperatur"].trigger.hysteresis
    assert hysteresis is not None
    assert hysteresis.off_above == 23.0
    assert any("angehoben" in note for note in result.notes)


def test_the_night_band_is_held_instead_of_regulated() -> None:
    """Nachts kühlt man ein Zelt nicht auf einen Sollwert, man verhindert die Extreme.

    Der Sollwert eines PID kommt aus `GrowPhase.targets['temperature']`; eine zweite
    Nachttemperatur wäre darüber nur mit einem erfundenen Messwert `temperature_night`
    ausdrückbar, den kein Sensor liefert.
    """
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    rules = _by_name(result)

    day = rules["ai:abluft:temperatur"]
    assert day.conditions.lights is not None and day.conditions.lights.value == "on"

    night = rules["ai:abluft:temperatur-nacht"]
    assert night.conditions.lights is not None and night.conditions.lights.value == "off"
    assert night.trigger.hysteresis is not None
    assert night.trigger.hysteresis.on_above == 23.0, "Nachtband, nicht Tagband"


def test_without_night_control_there_is_only_one_temperature_rule() -> None:
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]},
        config=SynthesisConfig(night_control=False),
    )
    rules = _by_name(result)
    assert "ai:abluft:temperatur-nacht" not in rules
    assert rules["ai:abluft:temperatur"].conditions.lights is None


# ── Feuchte ─────────────────────────────────────────────────────────────────────


def test_the_dehumidifier_uses_the_band_from_the_cascade() -> None:
    result = _synth(
        {
            DeviceRole.DEHUMIDIFIER: [
                _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.ON_OFF)
            ]
        }
    )
    rule = _by_name(result)["ai:entfeuchter:feuchte"]
    assert rule.trigger.hysteresis is not None
    assert rule.trigger.hysteresis.on_above is not None


def test_a_dimmable_dehumidifier_gets_a_pid_instead_of_power() -> None:
    """WP-477, Benutzeranfrage (2026-09-22): ein dimmbarer Be-/Entfeuchter (z. B. ein
    AC-Infinity-Gerät mit Stufen 0–10) soll stufenlos nachgeregelt werden wie die Temperatur —
    nicht nur zwischen 0 % und einem festen Ausschlag springen (das war der Zwischenschritt
    WP-476: `power=True` durch einen fixen Prozentwert ersetzt, aber immer noch ein
    Zwei-Zustands-Schalter mit Hysterese)."""
    result = _synth(
        {
            DeviceRole.DEHUMIDIFIER: [
                _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.PERCENT)
            ]
        }
    )
    rule = _by_name(result)["ai:entfeuchter:feuchte"]
    assert rule.trigger.hysteresis is None
    assert rule.trigger.continuous is True
    assert rule.action.power is None
    assert rule.action.output is None
    assert rule.action.pid is not None
    assert rule.action.pid.direction is Direction.INVERSE
    assert rule.constraints.max_output == 100.0


def test_a_dimmable_humidifier_gets_a_pid_instead_of_power() -> None:
    result = _synth(
        {DeviceRole.HUMIDIFIER: [_device("befeuchter", DeviceRole.HUMIDIFIER, ControlMode.PERCENT)]}
    )
    rule = _by_name(result)["ai:befeuchter:feuchte"]
    assert rule.trigger.hysteresis is None
    assert rule.trigger.continuous is True
    assert rule.action.power is None
    assert rule.action.pid is not None
    assert rule.action.pid.direction is Direction.DIRECT


def test_a_staged_humidifier_switches_with_hysteresis_at_a_fixed_output() -> None:
    """WP-546: `humidifier_mode = "stage"` — wie der AC-Infinity-KI-Modus: feste Stufe, ein/aus."""
    befeuchter = _device("befeuchter", DeviceRole.HUMIDIFIER, ControlMode.PERCENT)
    result = _synth(
        {DeviceRole.HUMIDIFIER: [befeuchter]},
        config=SynthesisConfig(humidifier_mode="stage", humidifier_stage_output=50.0),
    )
    rule = _by_name(result)["ai:befeuchter:feuchte"]
    assert rule.trigger.hysteresis is not None
    assert rule.trigger.continuous is False
    assert rule.action.pid is None
    assert rule.action.output == 50.0


def test_a_humidity_boost_not_above_the_base_load_creates_no_exhaust_humidity_rule() -> None:
    """Sonst verdrängt die Regel (HIGH, Halten) den Temperaturregler, solange die Abluft auf der
    Grundlast steht — live am 10.10.: 27,2 °C und die Abluft blieb auf 30 %."""
    devices = {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, ControlMode.PERCENT)]}
    flach = _synth(
        devices, config=SynthesisConfig(exhaust_base_output=30.0, humidity_boost_output=30.0)
    )
    assert "ai:abluft:feuchte" not in _by_name(flach)
    assert "ai:abluft:temperatur" in _by_name(flach)
    hoch = _synth(
        devices, config=SynthesisConfig(exhaust_base_output=30.0, humidity_boost_output=50.0)
    )
    assert "ai:abluft:feuchte" in _by_name(hoch)


def test_a_vpd_staged_humidifier_switches_on_the_vpd_metric() -> None:
    """WP-546c: an über dem VPD-Maximum, aus zwischen Ziel und Maximum — folgt der Wärme."""
    befeuchter = _device("befeuchter", DeviceRole.HUMIDIFIER, ControlMode.PERCENT)
    result = _synth(
        {DeviceRole.HUMIDIFIER: [befeuchter]},
        config=SynthesisConfig(humidifier_mode="vpd_stage", humidifier_stage_output=50.0),
    )
    rule = _by_name(result)["ai:befeuchter:feuchte"]
    assert rule.trigger.source is Source.METRIC
    assert rule.trigger.key == "vpd"
    hysteresis = rule.trigger.hysteresis
    assert hysteresis is not None
    vpd = FLOWER_TARGETS["vpd"]
    assert hysteresis.on_above == vpd["max"]
    assert vpd["target"] < (hysteresis.off_below or 0.0) < vpd["max"]
    assert rule.action.output == 50.0


def test_exhaust_gets_a_vpd_boost_rule_only_when_configured() -> None:
    """WP-546b: Abluft hoch, wenn der VPD unter die Untergrenze fällt — Vorgabe aus."""
    abluft = _device("abluft", DeviceRole.EXHAUST, ControlMode.PERCENT)
    devices = {DeviceRole.EXHAUST: [abluft]}
    assert "ai:abluft:vpd" not in _by_name(_synth(devices))

    rule = _by_name(_synth(devices, config=SynthesisConfig(vpd_boost_output=60.0)))["ai:abluft:vpd"]
    assert rule.trigger.source is Source.METRIC
    assert rule.trigger.key == "vpd"
    assert rule.trigger.threshold is not None
    assert rule.trigger.threshold.below == FLOWER_TARGETS["vpd"]["min"]
    assert rule.trigger.threshold.release is not None
    assert rule.trigger.threshold.release > rule.trigger.threshold.below
    assert rule.action.output == 60.0


def test_an_on_off_dehumidifier_still_gets_power_not_a_pid() -> None:
    """Der bisherige Zweig bleibt unverändert — ein Relais kennt kein „Stufe 6"."""
    result = _synth(
        {
            DeviceRole.DEHUMIDIFIER: [
                _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.ON_OFF)
            ]
        }
    )
    rule = _by_name(result)["ai:entfeuchter:feuchte"]
    assert rule.trigger.hysteresis is not None
    assert rule.action.output is None
    assert rule.action.pid is None
    assert rule.action.power is True


def test_every_threshold_can_be_traced_back_to_its_origin() -> None:
    """„Warum lief das Gerät?" muss eine Antwort haben, die man aufschreiben kann (§2)."""
    result = _synth(
        {
            DeviceRole.DEHUMIDIFIER: [
                _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.ON_OFF)
            ]
        }
    )
    description = _by_name(result)["ai:entfeuchter:feuchte"].description or ""
    assert "VPD" in description and "erlaubt" in description and "geregelt" in description


def test_the_exhaust_also_gets_a_humidity_rule() -> None:
    """Ohne Entfeuchter ist sie das **einzige** Mittel gegen zu hohe Feuchte."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    rule = _by_name(result)["ai:abluft:feuchte"]
    assert rule.trigger.threshold is not None
    assert rule.action.output == 50.0


def test_the_humidity_fallback_stays_close_to_the_base_load() -> None:
    """WP-475: der Feuchte-Rückfall hebt die Abluft **eine** Stufe über die Grundlast,
    nicht fünf. Vorher sprang er von 40 % auf 90 % — im Backtest über 48 gemessene
    Stunden lag die Abluft dadurch 14,4 % der Zeit auf Stufe 9, während das
    Referenzgerät derselben Box zwischen Stufe 4 und 5 blieb (siehe
    `SynthesisConfig.humidity_boost_output`)."""
    config = SynthesisConfig()
    assert config.humidity_boost_output == 50.0
    assert (
        config.humidity_boost_output > config.exhaust_base_output
    ), "der Feuchte-Rueckfall muss ueber der Grundlast liegen, sonst bewirkt er nichts"


def test_the_humidity_pid_has_enough_slack_for_a_ten_percent_step_device() -> None:
    """WP-480: ein dimmbarer Be-/Entfeuchter am selben AC-Infinity-Controller wie die
    Abluft rundet auf 10-%-Schritte. Im Backtest über 30 gemessene Stunden reichte schon
    die kleinste Stufe (10 %), um die Feuchte binnen einer Minute übers Ziel zu schiessen —
    bei Toleranz 1,0 schaltete das Gerät 261-mal, bei Toleranz 3,0/Totzone 2,0 nur 25-mal,
    ohne das erlaubte Band (typischerweise 55–70 %) zu verlassen (siehe
    `SynthesisConfig.humidity_tolerance`)."""
    config = SynthesisConfig()
    assert config.humidity_tolerance == 3.0
    assert config.humidity_deadband == 2.0


def test_an_on_off_exhaust_gets_power_not_a_percent_for_the_humidity_fallback() -> None:
    """Dieselbe Unterscheidung wie bei der Grundlast (Live-Vorfall `site-001`,
    2026-09-18): eine nicht-dimmbare Abluft kennt kein „90 %" — und eine einzelne
    Schwelle wäre mit `power` ohnehin nicht erlaubt (Spec §19), also eine Hysterese
    wie beim Entfeuchter."""
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, mode=ControlMode.ON_OFF)]}
    )
    rule = _by_name(result)["ai:abluft:feuchte"]
    hysteresis = rule.trigger.hysteresis
    assert hysteresis is not None
    assert hysteresis.on_above is not None and hysteresis.off_below is not None
    assert hysteresis.off_below < hysteresis.on_above
    assert rule.action.output is None
    assert rule.action.power is True


def test_humidity_beats_temperature_when_the_template_says_so() -> None:
    """In der späten Blüte sind 70 % ein Schimmelrisiko, zwei Grad zu warm sind es nicht."""
    devices = {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]}
    rules = _by_name(_synth(devices, priority_order=["humidity", "temperature", "vpd"]))
    assert rules["ai:abluft:feuchte"].priority is Priority.HIGH
    assert rules["ai:abluft:temperatur"].priority is Priority.NORMAL

    other = _by_name(_synth(devices, priority_order=["temperature", "humidity"]))
    assert other["ai:abluft:feuchte"].priority is Priority.NORMAL


# ── Rampen, Hinweise, Auslassungen ──────────────────────────────────────────────


def test_the_ramp_moves_the_setpoint_over_the_phase() -> None:
    targets = {
        "temperature": {"min": 20.0, "target": 22.0, "max": 25.0},
        "humidity": {"min": 38.0, "target": 45.0, "max": 52.0},
    }
    ramps = {"temperature": [{"day": 0, "target": 25.0}, {"day": 21, "target": 21.0}]}
    heater = {DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)]}

    early = _by_name(_synth(heater, targets=targets, ramps=ramps, day=0))
    late = _by_name(_synth(heater, targets=targets, ramps=ramps, day=21))
    assert early["ai:heizung:temperatur"].trigger.hysteresis.off_above == 25.0
    assert late["ai:heizung:temperatur"].trigger.hysteresis.off_above == 21.0


def test_an_estimated_leaf_temperature_is_reported() -> None:
    """Eine VPD aus einer geratenen Blatttemperatur ist eine Schätzung und soll nicht
    aussehen wie eine Messung."""
    targets = {**FLOWER_TARGETS, "leaf_vpd": {"min": 1.0, "target": 1.1, "max": 1.3}}
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]}, targets=targets)
    assert any("geschätzt" in note for note in result.notes)
    assert str(DEFAULT_LEAF_OFFSET_K).rstrip("0").rstrip(".") in " ".join(result.notes)


def test_a_measured_leaf_offset_is_not_reported_as_estimated() -> None:
    targets = {**FLOWER_TARGETS, "leaf_vpd": {"min": 1.0, "target": 1.1, "max": 1.3}}
    result = _synth(
        {DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]},
        targets=targets,
        config=SynthesisConfig(leaf_offset_k=1.4),
    )
    assert not any("geschätzt" in note for note in result.notes)


def test_without_a_leaf_vpd_target_no_leaf_temperature_is_estimated() -> None:
    """WP-445: das Ziel `vpd` ist die Luft-VPD — es wird nichts über ein Blatt geschätzt."""
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]})
    assert not any("Blatttemperatur" in note for note in result.notes)


def test_pump_and_co2_are_named_as_skipped_not_silently_dropped() -> None:
    """Sie werden im ersten Wurf nicht geregelt (Entwurf §6.4) — aber verschwiegen wird
    das nicht."""
    result = _synth(
        {
            DeviceRole.PUMP: [_device("pumpe", DeviceRole.PUMP, ControlMode.ON_OFF)],
            DeviceRole.CO2: [_device("co2", DeviceRole.CO2, ControlMode.ON_OFF)],
        }
    )
    assert result.rules == []
    assert {device for device, _ in result.skipped} == {"pumpe", "co2"}
    assert all("§6.4" in reason for _, reason in result.skipped)


def test_a_phase_without_targets_produces_notes_instead_of_rules() -> None:
    result = _synth({DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST)]}, targets={})
    assert not any(rule.name.endswith("temperatur") for rule in result.rules)
    assert len(result.notes) >= 2


def test_a_complete_tent_gets_a_readable_rule_set() -> None:
    """Der Regelsatz aus dem Entwurf §6.2.1 — das, was der Benutzer zu sehen bekommt."""
    result = _synth(
        {
            DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, min_output=20.0)],
            DeviceRole.CIRCULATION: [_device("umluft", DeviceRole.CIRCULATION)],
            DeviceRole.LIGHT: [_device("licht", DeviceRole.LIGHT)],
            DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)],
            DeviceRole.DEHUMIDIFIER: [
                _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.ON_OFF)
            ],
        }
    )
    names = sorted(_by_name(result))
    assert names == [
        "ai:abluft:feuchte",
        "ai:abluft:temperatur",
        "ai:abluft:temperatur-nacht",
        "ai:entfeuchter:feuchte",
        "ai:heizung:temperatur",
        "ai:heizung:temperatur-nacht",
        "ai:licht:plan",
        "ai:umluft:grundlast",
    ]
    for rule in result.rules:
        assert rule.describe(), "jede Regel muss einen Klartext haben"
        assert rule.conditions.phase == "Blüte", "jede Regel ist an ihre Phase gebunden"


# ── Die mitgelieferten Templates, durch die Synthese gefahren ───────────────────


def _full_tent() -> dict[DeviceRole, list[Device]]:
    return {
        DeviceRole.EXHAUST: [_device("abluft", DeviceRole.EXHAUST, min_output=20.0)],
        DeviceRole.CIRCULATION: [_device("umluft", DeviceRole.CIRCULATION)],
        DeviceRole.LIGHT: [_device("licht", DeviceRole.LIGHT)],
        DeviceRole.HEATER: [_device("heizung", DeviceRole.HEATER, ControlMode.ON_OFF)],
        DeviceRole.HUMIDIFIER: [_device("befeuchter", DeviceRole.HUMIDIFIER, ControlMode.ON_OFF)],
        DeviceRole.DEHUMIDIFIER: [
            _device("entfeuchter", DeviceRole.DEHUMIDIFIER, ControlMode.ON_OFF)
        ],
    }


def _bundled_phases() -> list[tuple[str, str, dict[str, Any]]]:
    from grow.phase_templates import load_bundled

    return [
        (str(header["key"]), str(phase["key"]), phase)
        for header, data, _ in load_bundled()
        for phase in data["phases"]
    ]


@pytest.mark.parametrize(("template_key", "phase_key", "phase"), _bundled_phases())
def test_every_bundled_phase_synthesizes_without_a_gap(
    template_key: str, phase_key: str, phase: dict[str, Any]
) -> None:
    """**Der Fund, der diesen Test verursacht hat.**

    Die Temperaturrampe der späten Blüte endete zunächst genau auf dem Bandminimum
    (20 °C bei `min: 20`). Damit ist Ein- gleich Ausschaltschwelle, die Hysterese
    unmöglich (§19) — und die Heizung bekäme am Ende der Phase **keine Regel mehr**,
    ausgerechnet in den kältesten Nächten des Durchlaufs.

    Der Fehler war in keinem einzelnen Zielwert zu sehen: er entsteht erst aus dem
    Zusammenspiel von Rampe und Band, und nur am letzten Tag. Deshalb wird jede
    mitgelieferte Phase an ihrem ersten **und** letzten Tag durch die Synthese gefahren.
    """
    days = [0]
    if isinstance(phase.get("planned_days"), int):
        days.append(int(phase["planned_days"]))

    for day in days:
        result = synthesize(
            phase_name=str(phase["name"]),
            targets=phase.get("targets") or {},
            ramps=phase.get("ramps") or {},
            light_schedule=phase.get("light_schedule") or {},
            day=day,
            devices=_full_tent(),
        )
        assert result.skipped == [], f"{template_key}/{phase_key}, Tag {day}: {result.skipped}"
        assert result.rules, f"{template_key}/{phase_key}, Tag {day}: kein Regelsatz"


def test_a_dark_phase_actively_turns_the_light_off() -> None:
    """Trocknung und Fermentation sind dunkel — und zwar aktiv, nicht zufällig."""
    from grow.phase_templates import load_bundled

    by_key = {header["key"]: data for header, data, _ in load_bundled()}
    drying = next(
        phase for phase in by_key["photoperiod-soil-standard"]["phases"] if phase["key"] == "drying"
    )
    result = synthesize(
        phase_name="Trocknung",
        targets=drying["targets"],
        ramps={},
        light_schedule=drying.get("light_schedule") or {},
        day=0,
        devices=_full_tent(),
    )
    assert "ai:licht:dunkel" in _by_name(result)


# ── Abluft-Feuchteregel hält (WP-433) ───────────────────────────────────────────


def test_the_exhaust_humidity_rule_gets_a_release_below_the_upper_limit() -> None:
    from automation.synthesis import HumidityBand, SynthesisConfig, _release_for

    band = HumidityBand(minimum=50.0, target=60.0, maximum=66.0, origin="Test")
    assert _release_for(band, SynthesisConfig()) == 63.0
    # nie unter den Zielwert der Phase
    assert _release_for(band, SynthesisConfig(humidity_release_margin=10.0)) == 60.0


def test_no_release_when_the_margin_makes_no_sense() -> None:
    from automation.synthesis import HumidityBand, SynthesisConfig, _release_for

    band = HumidityBand(minimum=1.0, target=2.0, maximum=2.0, origin="Test")
    assert _release_for(band, SynthesisConfig(humidity_release_margin=5.0)) is None
