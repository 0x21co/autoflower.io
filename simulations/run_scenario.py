"""Faehrt ein Szenario und zeigt den Verlauf (Spec §49).

    docker compose -f docker/docker-compose.yml run --rm backend \
        python /simulations/run_scenario.py humidity_spike_after_lights_off

Ohne Argument werden die verfuegbaren Szenarien aufgelistet.

Optionen:
    --ingest        Messwerte in die Datenbank schreiben (legt einen Grow #9000 an)
    --compare NAME  zweites Szenario gegenrechnen und beide vergleichen (Spec §42)
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import core.registry  # noqa: F401 — registriert alle ORM-Modelle
from core.clock import SystemClock
from core.config import get_settings
from core.database import Database
from core.events import EventBus
from core.logging import configure_logging, get_logger
from devices.registry import DriverRegistry
from simulation.runner import (
    SimulationRun,
    SimulationRunner,
    build_drivers,
    ingest_run,
    provision,
)
from simulation.scenario import available_scenarios, load_scenario

log = get_logger("simulation")
SCENARIO_DIR = Path("/simulations/scenarios")


def _bar(value: float, low: float, high: float, width: int = 28) -> str:
    """Kleiner Balken fuer die Textausgabe."""
    span = max(high - low, 0.001)
    filled = int(round((min(high, max(low, value)) - low) / span * width))
    return "█" * filled + "·" * (width - filled)


def _report(run: SimulationRun) -> None:
    scenario = run.scenario
    log.info("Szenario: %s", scenario.name)
    if scenario.question:
        log.info("Frage:    %s", scenario.question.strip())
    log.info("Dauer:    %.0f h, Schritt %.0f s", scenario.duration_hours, scenario.step_seconds)
    log.info("")
    log.info("  Zeit    Licht  Abluft   Temp      RH     VPD    CO2   RH-Verlauf")

    for hour in range(0, int(scenario.duration_hours) + 1):
        sample = run.at_time((int(run.started_at.hour) + hour) % 24)
        if sample is None:
            continue
        light = sample.outputs.get("light-main", 0.0)
        exhaust = sample.outputs.get("exhaust-main", 0.0)
        log.info(
            "  %02d:00  %5.0f%%  %5.0f%%  %5.1f°C  %5.1f%%  %5.2f  %5.0f  %s",
            sample.at.hour,
            light,
            exhaust,
            sample.air_temperature,
            sample.relative_humidity,
            sample.vpd,
            sample.co2,
            _bar(sample.relative_humidity, 30.0, 90.0),
        )

    humidity = [sample.relative_humidity for sample in run.samples]
    temperature = [sample.air_temperature for sample in run.samples]
    log.info("")
    log.info(
        "  RH   min %.1f %%  max %.1f %%  Mittel %.1f %%",
        min(humidity),
        max(humidity),
        sum(humidity) / len(humidity),
    )
    log.info(
        "  Temp min %.1f °C  max %.1f °C  Mittel %.1f °C",
        min(temperature),
        max(temperature),
        sum(temperature) / len(temperature),
    )
    log.info(
        "  RH-Peak nach Lights-Off (3 h): %.1f %%",
        run.humidity_peak_after_lights_off(),
    )
    log.info("  Energie %.2f kWh   Wasser %.0f ml   Kondensat %.0f g",
             run.energy_wh / 1000.0, run.water_ml, run.condensation_g)

    deviation = run.deviation()
    if deviation is not None and run.scenario.evaluate is not None:
        mean, worst, count = deviation
        log.info(
            "  %s: Mittel %.3f  max %.3f  (%d Proben, %.0f–%.0f h)",
            run.scenario.evaluate.describe(),
            mean,
            worst,
            count,
            run.scenario.evaluate.from_hour,
            run.scenario.evaluate.to_hour,
        )


def _compare(first: SimulationRun, second: SimulationRun) -> None:
    """Vergleich zweier Laeufe (Spec §42, §43)."""
    log.info("")
    log.info("  Vergleich%s%s", " " * 16, "")
    log.info("  %-22s %12s %12s", "", first.scenario.name[:12], second.scenario.name[:12])
    rows = (
        ("RH-Peak nach Lights-Off (%)", first.humidity_peak_after_lights_off(),
         second.humidity_peak_after_lights_off()),
        ("RH-Peak gesamt (%)", max(s.relative_humidity for s in first.samples),
         max(s.relative_humidity for s in second.samples)),
        ("RH-Mittel (%)", sum(s.relative_humidity for s in first.samples) / len(first.samples),
         sum(s.relative_humidity for s in second.samples) / len(second.samples)),
        ("Temp-Peak (°C)", max(s.air_temperature for s in first.samples),
         max(s.air_temperature for s in second.samples)),
        ("Energie (kWh)", first.energy_wh / 1000.0, second.energy_wh / 1000.0),
        ("Kondensat (g)", first.condensation_g, second.condensation_g),
    )
    for label, left, right in rows:
        log.info("  %-22s %12.2f %12.2f  %+.2f", label, left, right, right - left)

    _compare_deviation(first, second)


def _compare_deviation(first: SimulationRun, second: SimulationRun) -> None:
    """Regelabweichung gegenrechnen — die Kennzahl fuer Spec §20.

    Nur wenn **beide** Laeufe denselben `evaluate`-Block tragen. Zwei verschiedene
    Bewertungen nebeneinander zu stellen waere kein Vergleich, sondern eine
    Verwechslung.
    """
    left_rule, right_rule = first.scenario.evaluate, second.scenario.evaluate
    if left_rule is None or right_rule is None:
        return
    if (left_rule.quantity, left_rule.target, left_rule.from_hour, left_rule.to_hour) != (
        right_rule.quantity,
        right_rule.target,
        right_rule.from_hour,
        right_rule.to_hour,
    ):
        log.info("  (Regelabweichung nicht vergleichbar: die evaluate-Blöcke unterscheiden sich)")
        return

    left, right = first.deviation(), second.deviation()
    if left is None or right is None:
        return
    for label, index in (("Abweichung Mittel", 0), ("Abweichung max", 1)):
        log.info(
            "  %-22s %12.3f %12.3f  %+.3f",
            label,
            left[index],
            right[index],
            right[index] - left[index],
        )


async def main() -> None:
    parser = argparse.ArgumentParser(description="motherplant.io-Szenario fahren")
    parser.add_argument("scenario", nargs="?", help="Name ohne .yaml")
    parser.add_argument("--ingest", action="store_true", help="Messwerte speichern")
    parser.add_argument("--compare", help="zweites Szenario gegenrechnen")
    args = parser.parse_args()

    configure_logging(level="INFO", fmt="text")

    if not args.scenario:
        log.info("Verfuegbare Szenarien:")
        for path in available_scenarios(SCENARIO_DIR):
            scenario = load_scenario(path)
            log.info("  %-40s %s", path.stem, scenario.description.strip().split("\n")[0])
        return

    settings = get_settings()
    registry = DriverRegistry()
    registry.discover()
    clock = SystemClock()

    scenario = load_scenario(SCENARIO_DIR / f"{args.scenario}.yaml")
    drivers = build_drivers(scenario, registry, clock)
    runner = SimulationRunner(scenario, drivers=drivers)
    run = await runner.run(sample_every_s=60.0)
    _report(run)

    if args.compare:
        other = load_scenario(SCENARIO_DIR / f"{args.compare}.yaml")
        other_run = await SimulationRunner(
            other, drivers=build_drivers(other, registry, clock)
        ).run(sample_every_s=60.0)
        _compare(run, other_run)

    if args.ingest:
        database = Database(settings)
        try:
            async with database.session_factory() as session:
                # Startdatum am Lauf ausrichten, sonst liegen die Messwerte vor dem
                # Beginn des Grows und "ganzer Grow" findet nichts.
                provisioned = await provision(
                    session, scenario, started_at=runner.start_at.date()
                )
                written = await ingest_run(
                    session, clock, EventBus(), provisioned, run.samples
                )
                await session.commit()
            log.info("")
            log.info("  %d Messwerte gespeichert, Grow %s", written, provisioned.grow_id)
        finally:
            await database.close()


if __name__ == "__main__":
    asyncio.run(main())
