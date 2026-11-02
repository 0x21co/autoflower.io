"""Physikalisches Modell der Growbox (Spec §49).

Die Tests prüfen nicht auf exakte Zahlen — das Modell soll nicht die Realität
vorhersagen, sondern sich wie sie verhalten. Geprüft wird also die **Richtung** und
die Größenordnung: Abluft kühlt, Licht heizt, Feuchte steigt nach Lights-Off.
"""

from __future__ import annotations

import pytest

from core.psychrometrics import absolute_humidity
from simulation.model import (
    BoxGeometry,
    BoxState,
    DeviceSpec,
    Environment,
    GrowBox,
    PlantModel,
    default_devices,
)

LIGHT = DeviceSpec(kind="light", heat_w=190.0, power_w=200.0, light_fraction=1.0)
EXHAUST = DeviceSpec(kind="exhaust", airflow_m3_h=180.0, power_w=85.0, mixing=0.3)
HUMIDIFIER = DeviceSpec(kind="humidifier", humidify_g_h=300.0, power_w=45.0)
DEHUMIDIFIER = DeviceSpec(kind="dehumidifier", humidify_g_h=-300.0, power_w=250.0, heat_w=200.0)
HEATER = DeviceSpec(kind="heater", heat_w=300.0, power_w=300.0)
AC = DeviceSpec(kind="ac", heat_w=-400.0, power_w=500.0)
CO2 = DeviceSpec(kind="co2", co2_g_h=6.0)
PUMP = DeviceSpec(kind="irrigation", water_ml_h=3000.0, power_w=18.0)


def _box(
    devices: dict[str, DeviceSpec] | None = None,
    state: BoxState | None = None,
    outside: Environment | None = None,
    noise: float = 0.0,
) -> GrowBox:
    return GrowBox(
        devices=devices if devices is not None else {"light": LIGHT, "exhaust": EXHAUST},
        state=state or BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0),
        outside=outside or Environment(temperature_c=21.0, relative_humidity=55.0),
        noise=noise,
    )


def _run(box: GrowBox, outputs: dict[str, float], minutes: float, dt: float = 10.0) -> None:
    for _ in range(int(minutes * 60 / dt)):
        box.step(outputs, dt)


# ── Grundlagen ──────────────────────────────────────────────────────────────────


def test_a_step_must_have_a_positive_duration() -> None:
    with pytest.raises(ValueError, match="dt_s"):
        _box().step({}, 0.0)


def test_elapsed_time_is_tracked() -> None:
    box = _box()
    _run(box, {}, minutes=5)
    assert box.state.elapsed_s == pytest.approx(300.0)


def test_unknown_device_in_outputs_is_ignored() -> None:
    """Ein Gerät, das das Modell nicht kennt, darf keinen Absturz auslösen."""
    box = _box()
    box.step({"gibt-es-nicht": 100.0}, 10.0)


# ── Wärmebilanz ────────────────────────────────────────────────────────────────


def test_light_heats_the_box() -> None:
    box = _box()
    before = box.state.air_temperature
    _run(box, {"light": 100.0, "exhaust": 30.0}, minutes=30)
    assert box.state.air_temperature > before + 2.0


def test_more_exhaust_means_a_cooler_box() -> None:
    """Die Grundlage jeder Klimaregelung — ohne das ergibt keine Regel Sinn."""
    warm = _box()
    _run(warm, {"light": 100.0, "exhaust": 25.0}, minutes=60)
    cool = _box()
    _run(cool, {"light": 100.0, "exhaust": 100.0}, minutes=60)
    assert cool.state.air_temperature < warm.state.air_temperature - 1.0


def test_heater_raises_and_ac_lowers_the_temperature() -> None:
    heated = _box({"heater": HEATER})
    _run(heated, {"heater": 100.0}, minutes=20)
    cooled = _box({"ac": AC})
    _run(cooled, {"ac": 100.0}, minutes=20)
    assert heated.state.air_temperature > 22.0
    assert cooled.state.air_temperature < 22.0


def test_without_devices_the_box_approaches_the_room() -> None:
    box = _box({}, state=BoxState(air_temperature=30.0, absolute_humidity_g_m3=12.0))
    _run(box, {}, minutes=240)
    assert box.state.air_temperature == pytest.approx(21.0, abs=1.5)


def test_thermal_mass_makes_the_box_react_slowly() -> None:
    """Ohne Trägheit würde jede Regel sofort ihr Ziel erreichen — und eine
    PID-Auslegung wäre nicht testbar (Spec §20)."""
    light = GrowBox(
        devices={"light": LIGHT},
        geometry=BoxGeometry(thermal_mass_kg=2.0),
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0),
        noise=0.0,
    )
    heavy = GrowBox(
        devices={"light": LIGHT},
        geometry=BoxGeometry(thermal_mass_kg=80.0),
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0),
        noise=0.0,
    )
    _run(light, {"light": 100.0}, minutes=10)
    _run(heavy, {"light": 100.0}, minutes=10)
    assert light.state.air_temperature > heavy.state.air_temperature


def test_transpiration_cools_the_air() -> None:
    """Verdampfen kostet Energie — ohne diesen Term wäre die Box zu heiss."""
    with_plants = GrowBox(
        devices={"light": LIGHT},
        plants=PlantModel(leaf_area_m2=2.0),
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0),
        noise=0.0,
    )
    without = GrowBox(
        devices={"light": LIGHT},
        plants=PlantModel(leaf_area_m2=0.0),
        geometry=BoxGeometry(substrate_capacity_ml=8000.0),
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0, substrate_moisture=0.0),
        noise=0.0,
    )
    _run(with_plants, {"light": 100.0}, minutes=30)
    _run(without, {"light": 100.0}, minutes=30)
    assert with_plants.state.air_temperature < without.state.air_temperature


# ── Feuchtebilanz ───────────────────────────────────────────────────────────────


def test_humidifier_raises_the_absolute_humidity() -> None:
    box = _box({"humidifier": HUMIDIFIER})
    before = box.state.absolute_humidity_g_m3
    _run(box, {"humidifier": 100.0}, minutes=5)
    assert box.state.absolute_humidity_g_m3 > before


def test_dehumidifier_lowers_it() -> None:
    box = _box(
        {"dehumidifier": DEHUMIDIFIER},
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=14.0, substrate_moisture=0.0),
    )
    before = box.state.absolute_humidity_g_m3
    _run(box, {"dehumidifier": 100.0}, minutes=5)
    assert box.state.absolute_humidity_g_m3 < before


def test_exhaust_pulls_humidity_toward_the_room() -> None:
    box = _box(
        {"exhaust": EXHAUST},
        state=BoxState(air_temperature=21.0, absolute_humidity_g_m3=16.0, substrate_moisture=0.0),
    )
    _run(box, {"exhaust": 100.0}, minutes=30)
    room = Environment(temperature_c=21.0, relative_humidity=55.0).absolute_humidity()
    assert box.state.absolute_humidity_g_m3 == pytest.approx(room, abs=1.0)


def test_humidity_rises_after_lights_off() -> None:
    """Der Fall aus Spec §2 und §31.

    Erst unter Licht einschwingen lassen, dann das Licht abschalten und dieselbe
    Abluft weiterlaufen lassen. Die relative Feuchte muss deutlich steigen.
    """
    box = GrowBox(
        devices=default_devices(),
        plants=PlantModel(leaf_area_m2=1.6),
        outside=Environment(temperature_c=21.0, relative_humidity=55.0),
        state=BoxState(
            air_temperature=22.0,
            absolute_humidity_g_m3=absolute_humidity(22.0, 58.0),
            mass_temperature=22.0,
            substrate_moisture=70.0,
        ),
        noise=0.0,
    )
    lit = {"light-main": 100.0, "exhaust-main": 20.0, "circulation-main": 60.0}
    _run(box, lit, minutes=240)
    humidity_with_light = box.state.relative_humidity

    dark = {**lit, "light-main": 0.0}
    _run(box, dark, minutes=180)

    assert box.state.relative_humidity > humidity_with_light + 5.0


def test_more_exhaust_lowers_the_peak_after_lights_off() -> None:
    """Die Kernaussage des Experiments aus Spec §43."""

    def peak(exhaust_at_night: float) -> float:
        box = GrowBox(
            devices=default_devices(),
            plants=PlantModel(leaf_area_m2=1.6),
            outside=Environment(temperature_c=21.0, relative_humidity=55.0),
            state=BoxState(
                air_temperature=22.0,
                absolute_humidity_g_m3=absolute_humidity(22.0, 58.0),
                mass_temperature=22.0,
                substrate_moisture=70.0,
            ),
            noise=0.0,
        )
        lit = {"light-main": 100.0, "exhaust-main": 20.0, "circulation-main": 60.0}
        _run(box, lit, minutes=240)
        _run(box, {**lit, "light-main": 0.0, "exhaust-main": exhaust_at_night}, minutes=180)
        return box.state.relative_humidity

    assert peak(75.0) < peak(20.0) - 2.0


def test_supersaturated_air_condenses() -> None:
    """Ein Sensor meldet nie 120 % — und das Kondensat wird ausgewiesen."""
    box = _box(
        {"humidifier": DeviceSpec(kind="humidifier", humidify_g_h=20_000.0)},
        state=BoxState(air_temperature=20.0, absolute_humidity_g_m3=17.0),
    )
    total = 0.0
    for _ in range(30):
        total += box.step({"humidifier": 100.0}, 10.0).condensation_g
    assert box.state.relative_humidity <= 100.0
    assert total > 0.0


# ── CO2 ─────────────────────────────────────────────────────────────────────────


def test_photosynthesis_consumes_co2_under_light() -> None:
    box = _box({"light": LIGHT}, state=BoxState(air_temperature=24.0, co2_ppm=900.0))
    _run(box, {"light": 100.0}, minutes=10)
    assert box.state.co2_ppm < 900.0


def test_respiration_raises_co2_in_the_dark() -> None:
    box = _box({}, state=BoxState(air_temperature=22.0, co2_ppm=300.0))
    _run(box, {}, minutes=10)
    assert box.state.co2_ppm > 300.0


def test_co2_injection_raises_the_level() -> None:
    box = _box({"co2": CO2}, state=BoxState(air_temperature=24.0, co2_ppm=420.0))
    _run(box, {"co2": 100.0}, minutes=5)
    assert box.state.co2_ppm > 420.0


def test_exhaust_flushes_co2_toward_the_room() -> None:
    box = _box({"exhaust": EXHAUST}, state=BoxState(air_temperature=22.0, co2_ppm=1400.0))
    _run(box, {"exhaust": 100.0}, minutes=15)
    assert box.state.co2_ppm == pytest.approx(420.0, abs=40.0)


def test_co2_never_goes_negative() -> None:
    box = _box(
        {"light": LIGHT},
        state=BoxState(air_temperature=24.0, co2_ppm=5.0),
    )
    _run(box, {"light": 100.0}, minutes=60)
    assert box.state.co2_ppm >= 0.0


# ── Substrat und Wasser ─────────────────────────────────────────────────────────


def test_substrate_dries_out_over_time() -> None:
    box = _box(
        {"light": LIGHT},
        state=BoxState(air_temperature=24.0, absolute_humidity_g_m3=10.0, substrate_moisture=80.0),
    )
    _run(box, {"light": 100.0}, minutes=180)
    assert box.state.substrate_moisture < 80.0


def test_irrigation_refills_the_substrate() -> None:
    box = _box(
        {"pump": PUMP},
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0, substrate_moisture=30.0),
    )
    _run(box, {"pump": 100.0}, minutes=30)
    assert box.state.substrate_moisture > 30.0


def test_substrate_moisture_stays_within_bounds() -> None:
    box = _box(
        {"pump": DeviceSpec(kind="irrigation", water_ml_h=100_000.0)},
        state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0, substrate_moisture=90.0),
    )
    _run(box, {"pump": 100.0}, minutes=60)
    assert box.state.substrate_moisture <= 100.0


def test_dry_substrate_stops_evaporating() -> None:
    """Sonst würde das Modell Wasser aus einem leeren Topf holen."""
    box = _box(
        {},
        state=BoxState(air_temperature=25.0, absolute_humidity_g_m3=8.0, substrate_moisture=0.0),
    )
    result = box.step({}, 10.0)
    assert result.evaporation_g_h == 0.0


# ── Energie ─────────────────────────────────────────────────────────────────────


def test_power_and_energy_are_accounted() -> None:
    """Grundlage der Energieauswertung in Spec §39."""
    box = _box({"light": LIGHT})
    result = box.step({"light": 50.0}, 3600.0)
    assert result.power_w == pytest.approx(100.0)
    assert result.energy_wh == pytest.approx(100.0)


def test_a_switched_off_device_uses_nothing() -> None:
    box = _box({"light": LIGHT})
    assert box.step({"light": 0.0}, 10.0).power_w == 0.0


# ── Reproduzierbarkeit ──────────────────────────────────────────────────────────


def test_the_same_seed_produces_the_same_curve() -> None:
    """Ohne Reproduzierbarkeit wäre ein Szenariovergleich wertlos (Spec §42, §49)."""

    def curve(seed: int) -> list[float]:
        box = GrowBox(
            devices={"light": LIGHT, "exhaust": EXHAUST},
            state=BoxState(air_temperature=22.0, absolute_humidity_g_m3=10.0),
            seed=seed,
        )
        values = []
        for _ in range(50):
            box.step({"light": 100.0, "exhaust": 40.0}, 10.0)
            values.append(box.read("temperature"))
        return values

    assert curve(42) == curve(42)
    assert curve(42) != curve(43)


def test_noise_can_be_switched_off_for_model_tests() -> None:
    box = _box(noise=0.0)
    box.step({"light": 100.0}, 10.0)
    assert box.read("temperature") == box.state.air_temperature


def test_readings_carry_noise_by_default() -> None:
    """Ein echter Sensor liefert keine glatte Kurve — sonst funktionieren
    Trendrechnung und Anomalieerkennung im Simulator besser als im Betrieb."""
    box = _box(noise=1.0)
    box.step({}, 10.0)
    values = [box.read("temperature") for _ in range(20)]
    assert len(set(values)) > 1


def test_reading_an_unknown_quantity_raises() -> None:
    with pytest.raises(KeyError):
        _box().read("gibt-es-nicht")


# ── Abgeleitete Größen ────────────────────────────────────────────────────────


def test_vpd_follows_temperature_and_humidity() -> None:
    state = BoxState(air_temperature=25.0, absolute_humidity_g_m3=absolute_humidity(25.0, 60.0))
    assert state.relative_humidity == pytest.approx(60.0, rel=1e-6)
    assert state.vpd == pytest.approx(1.268, rel=0.02)


def test_leaves_are_warmer_under_light() -> None:
    state = BoxState(air_temperature=25.0, absolute_humidity_g_m3=12.0)
    assert state.leaf_temperature(light_fraction=1.0, mixing=0.0) > state.air_temperature
    assert state.leaf_temperature(light_fraction=0.0, mixing=0.0) == state.air_temperature


def test_circulation_brings_leaves_closer_to_air_temperature() -> None:
    state = BoxState(air_temperature=25.0, absolute_humidity_g_m3=12.0)
    still = state.leaf_temperature(light_fraction=1.0, mixing=0.0)
    stirred = state.leaf_temperature(light_fraction=1.0, mixing=1.0)
    assert stirred < still


def test_leaf_vpd_is_higher_than_air_vpd_under_light() -> None:
    state = BoxState(air_temperature=25.0, absolute_humidity_g_m3=absolute_humidity(25.0, 60.0))
    assert state.leaf_vpd(light_fraction=1.0, mixing=0.0) > state.vpd


def test_dew_point_reached_is_reported() -> None:
    dry = BoxState(air_temperature=25.0, absolute_humidity_g_m3=absolute_humidity(25.0, 60.0))
    wet = BoxState(air_temperature=25.0, absolute_humidity_g_m3=absolute_humidity(25.0, 100.0))
    assert dry.dew_point_reached is False
    assert wet.dew_point_reached is True


def test_geometry_derives_volume_and_area() -> None:
    geometry = BoxGeometry(width_m=1.0, depth_m=1.0, height_m=2.0)
    assert geometry.volume_m3 == pytest.approx(2.0)
    assert geometry.floor_area_m2 == pytest.approx(1.0)


def test_air_changes_per_hour_are_reported() -> None:
    """Für die Erklärbarkeit: der Runner soll begründen können, warum die
    Feuchte gefallen ist (Spec §2)."""
    box = _box({"exhaust": EXHAUST})
    result = box.step({"exhaust": 100.0}, 10.0)
    assert result.air_changes_per_hour == pytest.approx(180.0 / box.geometry.volume_m3)
