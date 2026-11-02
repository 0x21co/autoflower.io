"""Simulationslauf und Anbindung an die Plattform (Spec §49)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.events import EventBus
from devices.models import Device
from devices.registry import DriverRegistry
from grow.models import Grow, Zone
from sensors.models import Measurement, Sensor
from simulation.runner import (
    SimulationRunner,
    build_drivers,
    ingest_run,
    provision,
)
from simulation.scenario import Scenario, load_scenario


def _scenario(**overrides: object) -> Scenario:
    data: dict[str, object] = {
        "name": "runner-test",
        "duration_hours": 2.0,
        "step_seconds": 10.0,
        "noise": 0.0,
        "light": {"lights_on": "07:00", "lights_off": "19:00", "output": 100.0},
        "start": {"air_temperature": 22.0, "relative_humidity": 58.0, "time_of_day": "17:00"},
        "devices": {
            "light-main": {
                "kind": "light",
                "heat_w": 190.0,
                "power_w": 200.0,
                "light_fraction": 1.0,
            },
            "exhaust-main": {
                "kind": "exhaust",
                "airflow_m3_h": 180.0,
                "power_w": 85.0,
                "mixing": 0.3,
                "setpoint": {"mode": "constant", "output": 40.0},
            },
        },
        "sensors": ["temperature", "humidity", "vpd"],
    }
    return Scenario.model_validate(data | overrides)


# ── Lauf ────────────────────────────────────────────────────────────────────────


async def test_run_produces_one_sample_per_step() -> None:
    run = await SimulationRunner(_scenario()).run()
    assert len(run.samples) == _scenario().steps


async def test_sampling_can_be_thinned_out() -> None:
    """8640 Punkte für 24 h braucht keine Auswertung."""
    run = await SimulationRunner(_scenario()).run(sample_every_s=600.0)
    assert len(run.samples) == 12


async def test_samples_carry_the_requested_quantities() -> None:
    run = await SimulationRunner(_scenario()).run(sample_every_s=600.0)
    assert set(run.samples[0].readings) == {"temperature", "humidity", "vpd"}


async def test_timestamps_advance_with_the_step_size() -> None:
    run = await SimulationRunner(_scenario(), start_at=datetime(2026, 8, 1, 17, 0, tzinfo=UTC)).run(
        sample_every_s=600.0
    )
    assert run.samples[0].at == datetime(2026, 8, 1, 17, 0, tzinfo=UTC)
    assert (run.samples[1].at - run.samples[0].at).total_seconds() == 600.0


async def test_light_follows_the_plan_across_the_run() -> None:
    run = await SimulationRunner(_scenario(duration_hours=4.0)).run(sample_every_s=600.0)
    lit = [s for s in run.samples if s.outputs["light-main"] > 0.0]
    dark = [s for s in run.samples if s.outputs["light-main"] == 0.0]
    assert lit and dark
    assert all(s.at.hour < 19 for s in lit)


async def test_energy_is_summed_over_the_run() -> None:
    run = await SimulationRunner(_scenario(duration_hours=1.0)).run()
    # Licht 200 W plus Abluft 40 % von 85 W über eine Stunde.
    assert run.energy_wh == pytest.approx(200.0 + 34.0, rel=0.05)


async def test_window_can_cross_midnight() -> None:
    run = await SimulationRunner(
        _scenario(
            duration_hours=8.0,
            start={"air_temperature": 22.0, "relative_humidity": 58.0, "time_of_day": "22:00"},
        )
    ).run(sample_every_s=1800.0)
    window = run.window(23, hours=3.0)
    hours = {sample.at.hour for sample in window}
    assert hours & {23, 0, 1}


async def test_humidity_peak_after_lights_off_is_measured() -> None:
    """Die "primary metric" des Experiments aus Spec §43."""
    run = await SimulationRunner(_scenario(duration_hours=6.0)).run(sample_every_s=300.0)
    peak = run.humidity_peak_after_lights_off(hours=3.0)
    assert 0.0 < peak <= 100.0


async def test_series_and_peak_helpers() -> None:
    run = await SimulationRunner(_scenario()).run(sample_every_s=600.0)
    series = run.series("temperature")
    assert len(series) == len(run.samples)
    assert run.peak("temperature") == max(series)


async def test_at_time_finds_the_closest_sample() -> None:
    run = await SimulationRunner(_scenario(duration_hours=4.0)).run(sample_every_s=600.0)
    sample = run.at_time(18)
    assert sample is not None
    assert sample.at.hour == 18


# ── Treiber im Pfad ─────────────────────────────────────────────────────────────


async def test_drivers_are_used_and_their_limits_apply(clock: FrozenClock) -> None:
    """Ein Lüfter, der unter 60 % nicht läuft, muss sich auch im Simulator so
    verhalten — sonst testet die Simulation etwas anderes als den Betrieb."""
    registry = DriverRegistry()
    registry.discover()
    scenario = _scenario()
    drivers = build_drivers(scenario, registry, clock)
    limited = registry.create(
        "simulation",
        device_id="exhaust-main",
        config={"min_output": 60.0, "dimming": True},
        clock=clock,
    )
    drivers["exhaust-main"] = limited

    run = await SimulationRunner(scenario, drivers=drivers).run(sample_every_s=600.0)
    assert all(sample.outputs["exhaust-main"] == 60.0 for sample in run.samples)


async def test_without_drivers_the_requested_output_is_used(clock: FrozenClock) -> None:
    run = await SimulationRunner(_scenario()).run(sample_every_s=600.0)
    assert all(sample.outputs["exhaust-main"] == 40.0 for sample in run.samples)


async def test_a_device_without_a_driver_still_runs(clock: FrozenClock) -> None:
    registry = DriverRegistry()
    registry.discover()
    scenario = _scenario()
    drivers = build_drivers(scenario, registry, clock)
    del drivers["exhaust-main"]
    run = await SimulationRunner(scenario, drivers=drivers).run(sample_every_s=1800.0)
    assert run.samples[0].outputs["exhaust-main"] == 40.0


# ── Anbindung an die Datenbank ──────────────────────────────────────────────────


async def test_provision_creates_grow_zone_sensors_and_devices(
    session: AsyncSession,
) -> None:
    scenario = _scenario()
    provisioned = await provision(session, scenario, grow_number=9100)

    grow = await session.get(Grow, provisioned.grow_id)
    assert grow is not None
    assert grow.name.endswith("runner-test")
    assert set(provisioned.sensor_ids) == {"temperature", "humidity", "vpd"}
    assert set(provisioned.device_ids) == {"light-main", "exhaust-main"}

    zone = await session.get(Zone, provisioned.zone_id)
    assert zone is not None
    assert zone.key == "canopy"


async def test_provision_is_idempotent(session: AsyncSession) -> None:
    scenario = _scenario()
    first = await provision(session, scenario, grow_number=9101)
    second = await provision(session, scenario, grow_number=9101)
    assert first.grow_id == second.grow_id
    assert first.sensor_ids == second.sensor_ids

    count = await session.scalar(
        select(func.count()).select_from(Sensor).where(Sensor.grow_id == first.grow_id)
    )
    assert count == 3


async def test_provisioned_devices_use_the_simulation_driver(
    session: AsyncSession,
) -> None:
    await provision(session, _scenario(), grow_number=9102)
    device = await session.get(Device, "exhaust-main")
    assert device is not None
    assert device.driver_type == "simulation"
    assert device.rated_power_w == 85.0


async def test_ingest_run_writes_measurements(
    session: AsyncSession, clock: FrozenClock, events: EventBus
) -> None:
    """Simulierte Daten gehen durch den normalen Ingest-Pfad — gleiche Kalibrierung,
    gleiche Plausibilitätsprüfung, gleiche Events wie echte Messwerte."""
    scenario = _scenario(duration_hours=1.0)
    provisioned = await provision(session, scenario, grow_number=9103)
    run = await SimulationRunner(scenario).run(sample_every_s=600.0)
    # Der Simulator kennt keine Wanduhr — seine Zeitachse beginnt an einem festen
    # Ankerdatum (`SimulationRunner._start_at`), unabhängig davon, wann der Test läuft.
    # Der Ingest prüft seit S3 (dem Review vom 2026-09-08) Zeitstempel gegen `now`;
    # die Testuhr wird darum auf den letzten Abtastpunkt vorgestellt, sonst wären
    # simulierte Werte aus der Sicht der Testuhr „aus der Zukunft".
    clock.advance((run.samples[-1].at - clock.now()).total_seconds())

    written = await ingest_run(session, clock, events, provisioned, run.samples)

    assert written == len(run.samples) * 3
    stored = await session.scalar(
        select(func.count())
        .select_from(Measurement)
        .where(Measurement.grow_id == provisioned.grow_id)
    )
    assert stored == written


async def test_ingested_values_are_readable_as_a_series(
    session: AsyncSession, clock: FrozenClock, events: EventBus
) -> None:
    from sensors.repository import MeasurementRepository

    scenario = _scenario(duration_hours=1.0)
    provisioned = await provision(session, scenario, grow_number=9104)
    run = await SimulationRunner(scenario).run(sample_every_s=300.0)
    # Dieselbe Begründung wie in `test_ingest_run_writes_measurements`.
    clock.advance((run.samples[-1].at - clock.now()).total_seconds())
    await ingest_run(session, clock, events, provisioned, run.samples)

    repository = MeasurementRepository(session=session, clock=clock)
    series = await repository.series(
        sensor_id=provisioned.sensor_ids["temperature"],
        start=run.samples[0].at,
        end=run.samples[-1].at,
        # Bewusst ein Bucket unter einer Minute: das liest die Rohtabelle. Die
        # Aggregate werden im Betrieb von der Refresh-Policy gefüllt, nicht im Test.
        bucket_seconds=30,
    )
    assert series.source == "raw"
    assert series.points
    assert series.unit == "celsius"


async def test_provisioned_grow_starts_when_the_run_starts(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Der Fehler, den erst das Diagramm gezeigt hat.

    Ohne `started_at` bekäme der Grow das heutige Datum, während die Messwerte am
    virtuellen Startzeitpunkt des Szenarios liegen. Eine Abfrage über den „ganzen Grow"
    (Spec §24) fände dann nichts, obwohl Tausende Werte in der Datenbank stehen.
    """
    from datetime import UTC, datetime

    scenario = _scenario()
    runner = SimulationRunner(scenario, start_at=datetime(2026, 5, 1, 12, 0, tzinfo=UTC))
    provisioned = await provision(
        session, scenario, grow_number=9200, started_at=runner.start_at.date()
    )

    grow = await session.get(Grow, provisioned.grow_id)
    assert grow is not None
    assert grow.started_at == date(2026, 5, 1)


async def test_an_existing_grow_is_pulled_back_for_an_earlier_run(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Sonst blieben die neuen Messwerte außerhalb der Laufzeit des Grows."""
    scenario = _scenario()
    first = await provision(session, scenario, grow_number=9201, started_at=date(2026, 6, 1))
    second = await provision(session, scenario, grow_number=9201, started_at=date(2026, 5, 1))

    assert first.grow_id == second.grow_id
    grow = await session.get(Grow, second.grow_id)
    assert grow is not None
    assert grow.started_at == date(2026, 5, 1)


# ── Stetige Regelung gegen Schwellwertregel (Spec §20, §42) ─────────────────────


async def test_a_pid_controller_holds_the_temperature_closer_than_a_threshold() -> None:
    """Das Akzeptanzkriterium von WP-011b, als Test.

    Beide Szenarien unterscheiden sich nur im `setpoint` der Abluft
    (`test_simulation_scenario.py` prüft das). Gemessen wird die mittlere Abweichung
    vom Zielwert im Fenster aus dem `evaluate`-Block — die Übergänge bei Lights-On und
    Lights-Off sind ausgenommen, weil keine Regelung eine sprunghafte Änderung der
    Wärmelast vorwegnehmen kann.

    Der Faktor ist gross (Größenordnung 10), darum steht hier eine klare Schranke und
    kein knapper Vergleich: ein Test, der bei 5 % Unterschied umfällt, prüft das
    Rauschen des Modells, nicht die Regelung.
    """
    directory = Path("/simulations/scenarios")
    pid_run = await SimulationRunner(load_scenario(directory / "temperature_pid.yaml")).run(
        sample_every_s=60.0
    )
    threshold_run = await SimulationRunner(
        load_scenario(directory / "temperature_threshold.yaml")
    ).run(sample_every_s=60.0)

    pid_deviation = pid_run.deviation()
    threshold_deviation = threshold_run.deviation()
    assert pid_deviation is not None and threshold_deviation is not None

    pid_mean, pid_worst, samples = pid_deviation
    threshold_mean, threshold_worst, _ = threshold_deviation

    assert samples > 500, "sonst ist das Mittel keins"
    assert (
        pid_mean < threshold_mean / 3.0
    ), f"PID {pid_mean:.3f} K gegen Schwelle {threshold_mean:.3f} K"
    assert pid_worst < threshold_worst, "auch die grösste Abweichung muss kleiner sein"


async def test_the_deviation_is_none_without_an_evaluation_block() -> None:
    """Die meisten Szenarien haben keine Bewertung — dann gibt es keine Zahl, und eine
    zu erfinden wäre schlimmer als keine."""
    run = await SimulationRunner(_scenario()).run()
    assert run.scenario.evaluate is None
    assert run.deviation() is None


# ── Lichtrampe gegen hartes Schalten (Spec §12, §20, §42) ───────────────────────


async def test_a_light_ramp_lowers_the_peak_deviation_at_lights_on() -> None:
    """Das Akzeptanzkriterium von WP-011c, als Test.

    Beide Szenarien unterscheiden sich nur in `ramp_minutes` am Lichtplan; die Abluft
    läuft in beiden als PID-Regler auf 25 °C. Bewertet wird nur die Stunde um
    Lights-On — über den ganzen Tag gemittelt verschwindet der Unterschied im
    eingeschwungenen Zustand.

    **Die Rampe wirkt auf die Spitze, nicht auf das Mittel.** Das ist der ehrliche
    Befund und wird hier so festgehalten: eine Zusicherung auf ein besseres Mittel wäre
    eine Behauptung, die die Messung nicht stützt.
    """
    directory = Path("/simulations/scenarios")
    ramp = await SimulationRunner(load_scenario(directory / "light_ramp.yaml")).run(
        sample_every_s=60.0
    )
    hard = await SimulationRunner(load_scenario(directory / "light_hard_switch.yaml")).run(
        sample_every_s=60.0
    )

    ramp_deviation = ramp.deviation()
    hard_deviation = hard.deviation()
    assert ramp_deviation is not None and hard_deviation is not None

    _, ramp_worst, samples = ramp_deviation
    hard_mean, hard_worst, _ = hard_deviation

    assert samples >= 55, "eine Stunde bei 60 s Abstand"
    assert (
        ramp_worst < hard_worst / 2.0
    ), f"Rampe {ramp_worst:.3f} K gegen hartes Schalten {hard_worst:.3f} K"
    assert hard_mean > 0.0, "sonst gibt es nichts zu vergleichen"


async def test_the_ramp_pair_differs_only_in_the_ramp() -> None:
    """Spec §42 — die Voraussetzung dafür, dass der Vergleich etwas aussagt."""
    directory = Path("/simulations/scenarios")
    ramp = load_scenario(directory / "light_ramp.yaml")
    hard = load_scenario(directory / "light_hard_switch.yaml")

    assert ramp.seed == hard.seed
    assert ramp.noise == hard.noise
    assert ramp.box == hard.box
    assert ramp.outside == hard.outside
    assert ramp.plants == hard.plants
    assert ramp.start == hard.start
    assert ramp.devices == hard.devices
    assert ramp.evaluate == hard.evaluate

    assert ramp.light.ramp_minutes > 0
    assert hard.light.ramp_minutes == 0
    assert (ramp.light.lights_on, ramp.light.lights_off) == (
        hard.light.lights_on,
        hard.light.lights_off,
    )
