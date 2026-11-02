"""Lasttest fuer den Telemetrie-Pfad (Akzeptanzkriterium WP-004).

Erzeugt 24 Stunden Telemetrie fuer 100 Sensoren im 10-Sekunden-Takt — 864 000
Messwerte — und misst danach, wie schnell die Chart-Abfragen darauf antworten.

Ausfuehren:

    docker compose -f docker/docker-compose.yml run --rm backend \
        python /simulations/load_telemetry.py

Optionen ueber Umgebungsvariablen:
    LOAD_SENSORS=100        Anzahl Sensoren
    LOAD_HOURS=24           Zeitraum in Stunden
    LOAD_INTERVAL_S=10      Messintervall
    LOAD_KEEP=0             1 = Daten nach dem Lauf stehen lassen

Der Lauf raeumt hinterher auf und laesst die Entwicklungsdatenbank so zurueck, wie er
sie gefunden hat.
"""

from __future__ import annotations

import asyncio
import math
import os
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, text

import core.registry  # noqa: F401 — registriert alle ORM-Modelle (Grow.devices braucht Device)
from core.clock import SystemClock
from core.config import get_settings
from core.database import Database
from core.logging import configure_logging, get_logger
from grow.models import Grow, Zone
from sensors.models import Measurement, Sensor, SensorType
from sensors.repository import MeasurementRepository
from sensors.schemas import TimeRange

log = get_logger("loadtest")

SENSORS = int(os.environ.get("LOAD_SENSORS", "100"))
HOURS = int(os.environ.get("LOAD_HOURS", "24"))
INTERVAL_S = int(os.environ.get("LOAD_INTERVAL_S", "10"))
KEEP = os.environ.get("LOAD_KEEP") == "1"
CHUNK = 20_000
GROW_NUMBER = 9999


def _value(sensor_index: int, step: int) -> float:
    """Plausible Tageskurve: Grundwert plus Tagesgang plus leichte Streuung."""
    day_fraction = (step * INTERVAL_S % 86_400) / 86_400
    return 24.0 + 2.5 * math.sin(2 * math.pi * day_fraction) + (sensor_index % 5) * 0.2


async def main() -> None:
    settings = get_settings()
    configure_logging(level="INFO", fmt="text")
    database = Database(settings)
    steps = HOURS * 3600 // INTERVAL_S
    total = steps * SENSORS

    log.info(
        "Lasttest: %d Sensoren, %d h, Intervall %d s -> %d Messwerte",
        SENSORS,
        HOURS,
        INTERVAL_S,
        total,
    )

    try:
        async with database.session_factory() as session:
            await session.execute(delete(Grow).where(Grow.number == GROW_NUMBER))
            if await session.get(SensorType, "temperature") is None:
                session.add(
                    SensorType(id="temperature", name="Lufttemperatur", unit="celsius")
                )
            grow = Grow(
                number=GROW_NUMBER, name="Lasttest", started_at=date.today()
            )
            session.add(grow)
            await session.flush()
            zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
            session.add(zone)
            await session.flush()
            sensors = [
                Sensor(
                    grow_id=grow.id,
                    zone_id=zone.id,
                    sensor_type_id="temperature",
                    name=f"Sensor {index:03d}",
                )
                for index in range(SENSORS)
            ]
            session.add_all(sensors)
            await session.commit()
            sensor_ids = [sensor.id for sensor in sensors]
            grow_id = grow.id
            zone_id = zone.id

        start = datetime.now(UTC) - timedelta(hours=HOURS)
        written = 0
        began = time.monotonic()

        async with database.session_factory() as session:
            batch: list[dict[str, object]] = []
            for step in range(steps):
                moment = start + timedelta(seconds=step * INTERVAL_S)
                for index, sensor_id in enumerate(sensor_ids):
                    batch.append(
                        {
                            "time": moment,
                            "sensor_id": sensor_id,
                            "grow_id": grow_id,
                            "zone_id": zone_id,
                            "sensor_type_id": "temperature",
                            "value": _value(index, step),
                            "unit": "celsius",
                            "quality": 1.0,
                        }
                    )
                if len(batch) >= CHUNK:
                    await session.execute(Measurement.__table__.insert(), batch)
                    await session.commit()
                    written += len(batch)
                    batch.clear()
                    elapsed = time.monotonic() - began
                    log.info(
                        "  %d/%d Messwerte (%.0f Zeilen/s)",
                        written,
                        total,
                        written / max(elapsed, 0.001),
                    )
            if batch:
                await session.execute(Measurement.__table__.insert(), batch)
                await session.commit()
                written += len(batch)

        ingest_seconds = time.monotonic() - began
        log.info(
            "Schreiben: %d Zeilen in %.1f s = %.0f Zeilen/s",
            written,
            ingest_seconds,
            written / ingest_seconds,
        )

        # Aggregate aktualisieren, wie es die Policy im Betrieb tut.
        refresh_engine = database.engine.execution_options(isolation_level="AUTOCOMMIT")
        began = time.monotonic()
        async with refresh_engine.connect() as connection:
            for view in ("measurement_1m", "measurement_5m", "measurement_1h"):
                await connection.execute(
                    text(f"CALL refresh_continuous_aggregate('{view}', NULL, NULL)")
                )
        log.info("Aggregate aktualisiert in %.1f s", time.monotonic() - began)

        # Chart-Abfragen messen.
        async with database.session_factory() as session:
            repository = MeasurementRepository(session=session, clock=SystemClock())
            for time_range in (
                TimeRange.HOUR,
                TimeRange.SIX_HOURS,
                TimeRange.DAY,
                TimeRange.WEEK,
                TimeRange.MONTH,
            ):
                window_start, window_end = repository.resolve_window(time_range)
                began = time.monotonic()
                series = await repository.series(
                    sensor_id=sensor_ids[0],
                    start=window_start,
                    end=window_end,
                    time_range=time_range,
                )
                single = (time.monotonic() - began) * 1000

                began = time.monotonic()
                combined = await repository.series_by_type(
                    grow_id=grow_id,
                    sensor_type_id="temperature",
                    start=window_start,
                    end=window_end,
                    time_range=time_range,
                )
                across = (time.monotonic() - began) * 1000

                log.info(
                    "%-7s Quelle %-14s Bucket %5ds | 1 Sensor %4d Punkte in %6.1f ms"
                    " | %d Sensoren %4d Punkte in %6.1f ms",
                    time_range.value,
                    series.source,
                    series.bucket_seconds,
                    len(series.points),
                    single,
                    SENSORS,
                    len(combined.points),
                    across,
                )

            began = time.monotonic()
            current = await repository.current_values(grow_id)
            log.info(
                "Dashboard: %d aktuelle Werte in %.1f ms",
                len(current),
                (time.monotonic() - began) * 1000,
            )

        async with database.session_factory() as session:
            size = await session.scalar(
                text("SELECT pg_size_pretty(hypertable_size('measurement'))")
            )
            log.info("Groesse der Hypertable: %s", size)

        if not KEEP:
            async with database.session_factory() as session:
                await session.execute(delete(Grow).where(Grow.number == GROW_NUMBER))
                await session.commit()
            log.info("Testdaten entfernt")
        else:
            log.info("Testdaten bleiben stehen (LOAD_KEEP=1), Grow #%d", GROW_NUMBER)
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(main())
