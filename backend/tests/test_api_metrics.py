"""Endpunkte für abgeleitete Kennzahlen (Spec §21, §44)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowPhase, Zone
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def grow(committed_session: AsyncSession) -> dict[str, str]:
    """Grow mit Phase, Zone und aktuellen Sensorwerten — committed."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(number=220, name="Metrik-API", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=datetime(2026, 8, 1, tzinfo=UTC),
            targets={
                "temperature": {"min": 22, "target": 25, "max": 28},
                "humidity": {"min": 45, "target": 55, "max": 62},
            },
        )
    )
    now = datetime.now(UTC)
    sensors: dict[str, str] = {}
    for type_id, value in (("temperature", 25.0), ("humidity", 60.0)):
        sensor = Sensor(
            grow_id=grow.id,
            zone_id=zone.id,
            sensor_type_id=type_id,
            name=f"Canopy {type_id}",
            last_value=value,
            last_seen_at=now,
        )
        session.add(sensor)
        await session.flush()
        sensors[type_id] = sensor.id
    await session.commit()
    return {"grow_id": grow.id, "zone_id": zone.id, **sensors}


async def test_current_metrics_are_computed_not_read(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """Das Dashboard soll den Stand von jetzt zeigen, nicht den letzten gespeicherten."""
    response = await client.get("/api/v1/metrics/current", params={"grow_id": grow["grow_id"]})
    assert response.status_code == 200
    by_metric = {item["metric"]: item for item in response.json()}

    assert by_metric["vpd"]["value"] == pytest.approx(1.268, rel=0.02)
    assert by_metric["vpd"]["unit"] == "kpa"
    assert by_metric["vpd"]["zone_key"] == "canopy"


async def test_metrics_carry_their_inputs(client: AsyncClient, grow: dict[str, str]) -> None:
    """Ohne die Eingangswerte kann eine Automation später nicht begründen, warum sie
    gehandelt hat (Spec §2)."""
    body = (await client.get("/api/v1/metrics/current", params={"grow_id": grow["grow_id"]})).json()
    vpd = next(item for item in body if item["metric"] == "vpd")
    assert vpd["inputs"] == {"temperature": 25.0, "humidity": 60.0}


async def test_current_metrics_of_an_unknown_grow_are_empty(client: AsyncClient) -> None:
    response = await client.get("/api/v1/metrics/current", params={"grow_id": "gibt-es-nicht"})
    assert response.status_code == 200
    assert response.json() == []


async def test_series_is_empty_before_anything_was_stored(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    response = await client.get(
        "/api/v1/metrics/series",
        params={"grow_id": grow["grow_id"], "metric": "vpd", "zone_id": grow["zone_id"]},
    )
    assert response.status_code == 200
    assert response.json()["points"] == []


async def test_recompute_fills_the_series(
    client: AsyncClient, grow: dict[str, str], committed_session: AsyncSession
) -> None:
    now = datetime.now(UTC)
    start = now - timedelta(hours=2)
    committed_session.add_all(
        [
            Measurement(
                time=start + timedelta(minutes=10 * i),
                sensor_id=grow[type_id],
                grow_id=grow["grow_id"],
                zone_id=grow["zone_id"],
                sensor_type_id=type_id,
                value=value,
                unit="",
            )
            for i in range(13)
            for type_id, value in (("temperature", 25.0), ("humidity", 60.0))
        ]
    )
    await committed_session.commit()

    response = await client.post(
        "/api/v1/metrics/recompute",
        json={
            "grow_id": grow["grow_id"],
            "start": start.isoformat(),
            "end": now.isoformat(),
            "step_minutes": 30,
        },
    )
    assert response.status_code == 200
    assert response.json()["written"] > 0

    series = (
        await client.get(
            "/api/v1/metrics/series",
            params={
                "grow_id": grow["grow_id"],
                "metric": "vpd",
                "zone_id": grow["zone_id"],
                "start": start.isoformat(),
                "end": now.isoformat(),
            },
        )
    ).json()
    assert series["unit"] == "kpa"
    assert len(series["points"]) >= 4


# ── VPD entsteht beim Ingest und ist auffindbar (WP-114) ────────────────────────


async def test_ingesting_temperature_and_humidity_produces_a_vpd(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """**Der Kern von WP-114.** Vorher rief `compute_and_store` niemand auf — die
    Tabelle `derived_metric` blieb leer, obwohl Temperatur und Feuchte lückenlos
    hereinkamen."""
    gemessen = datetime.now(UTC)
    antwort = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {
                    "sensor_id": grow["temperature"],
                    "value": 25.0,
                    "timestamp": gemessen.isoformat(),
                },
                {
                    "sensor_id": grow["humidity"],
                    "value": 60.0,
                    "timestamp": gemessen.isoformat(),
                },
            ]
        },
    )
    assert antwort.json()["accepted"] == 2, antwort.text

    reihe = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "range": "1h"},
        )
    ).json()
    assert reihe["points"], "kein VPD nach dem Ingest"
    # 25 °C bei 60 % ergeben rund 1,27 kPa.
    assert reihe["points"][-1]["value"] == pytest.approx(1.27, abs=0.05)


async def test_the_vpd_is_found_without_naming_a_zone(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """**Die Falle, an der der Verlauf hing.**

    `zone_id` hatte als Vorgabe `""`. Das ist für grow-weite Kennzahlen wie den
    Zonengradienten richtig — VPD trägt aber eine echte Zonen-ID. Die Abfrage war
    syntaktisch einwandfrei und konnte nie etwas treffen.
    """
    gemessen = datetime.now(UTC)
    await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {
                    "sensor_id": grow["temperature"],
                    "value": 25.0,
                    "timestamp": gemessen.isoformat(),
                },
                {"sensor_id": grow["humidity"], "value": 60.0, "timestamp": gemessen.isoformat()},
            ]
        },
    )

    ohne_zone = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "range": "1h"},
        )
    ).json()
    assert ohne_zone["points"], "ohne Zonenangabe nichts gefunden"
    # Die Antwort benennt die Zone, die sie genommen hat — statt schweigend eine zu waehlen.
    assert ohne_zone["zone_id"] == grow["zone_id"]

    # Ausdruecklich "" bleibt die grow-weite Sicht und findet den zonengebundenen VPD nicht.
    grow_weit = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "zone_id": "", "range": "1h"},
        )
    ).json()
    assert grow_weit["points"] == []


async def test_the_derived_value_carries_the_measurement_timestamp(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """Sonst laegen VPD- und Temperaturkurve im Diagramm sichtbar gegeneinander
    verschoben — der VPD gehoert auf den Zeitpunkt seiner Messung, nicht auf den
    Zeitpunkt seiner Berechnung.

    Neunzig Sekunden zurueck, nicht mehr: `Sensor.stale_after_s` steht auf 120, und ein
    aelterer Wert gilt zu Recht als veraltet — aus ihm wird bewusst keine Kennzahl mehr
    gerechnet (§35). Nachtraeglich eingespielte Historie bekommt ihren VPD ueber
    `POST /metrics/recompute`, nicht ueber den Ingest.
    """
    gemessen = datetime.now(UTC) - timedelta(seconds=90)
    await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {
                    "sensor_id": grow["temperature"],
                    "value": 24.0,
                    "timestamp": gemessen.isoformat(),
                },
                {"sensor_id": grow["humidity"], "value": 55.0, "timestamp": gemessen.isoformat()},
            ]
        },
    )
    reihe = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "range": "1h"},
        )
    ).json()
    assert reihe["points"]
    gestempelt = datetime.fromisoformat(reihe["points"][-1]["time"])
    # Der Bucket der Ein-Stunden-Ansicht ist zehn Sekunden breit. Laege der Stempel bei
    # „jetzt" statt beim Messzeitpunkt, waere der Abstand die vollen neunzig Sekunden.
    assert abs((gestempelt - gemessen).total_seconds()) < 30


async def test_recomputed_values_show_up_in_a_view_that_uses_an_aggregate(
    client: AsyncClient, grow: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Der Fund, der beim Fahren am laufenden Stack auffiel.**

    Nachgerechnete Werte landen **links** vom Wasserzeichen der Verdichtungsstufen, also
    in einem bereits materialisierten Bereich — und den rechnet Timescale nicht von
    selbst neu. `materialized_only = false` hilft nur rechts davon, wo laufende
    Messwerte ankommen. Gemessen: 888 nachgerechnete Werte, und die 24-Stunden-Ansicht
    zeigte **einen** Punkt.

    Dieser Test nimmt bewusst `range=24h`: dessen Bucket ist fünf Minuten breit und wird
    aus `derived_metric_5m` bedient. Der Test daneben arbeitet mit einem Zwei-Stunden-
    Fenster, liest damit die Rohtabelle und hätte den Fehler nie bemerkt.
    """
    now = datetime.now(UTC)
    start = now - timedelta(hours=6)
    committed_session.add_all(
        [
            Measurement(
                time=start + timedelta(minutes=15 * i),
                sensor_id=grow[type_id],
                grow_id=grow["grow_id"],
                zone_id=grow["zone_id"],
                sensor_type_id=type_id,
                value=value,
                unit="",
            )
            for i in range(20)
            for type_id, value in (("temperature", 25.0), ("humidity", 60.0))
        ]
    )
    await committed_session.commit()

    nachgerechnet = await client.post(
        "/api/v1/metrics/recompute",
        json={
            "grow_id": grow["grow_id"],
            "start": start.isoformat(),
            "end": now.isoformat(),
            "step_minutes": 15,
        },
    )
    assert nachgerechnet.json()["written"] > 0, nachgerechnet.text

    reihe = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "range": "24h"},
        )
    ).json()
    # Ohne das Auffrischen bliebe hier hoechstens der eine Punkt rechts vom
    # Wasserzeichen stehen.
    assert len(reihe["points"]) > 5, reihe


async def test_the_whole_grow_view_uses_the_same_window_as_the_measurements(
    client: AsyncClient, grow: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Vom Benutzer gemeldet: „VPD wird gar nicht angezeigt."**

    Der Kennzahlen-Endpunkt rechnete sein Zeitfenster selbst und nahm für „ganzer Grow"
    stur ein Jahr, während `/measurements/series` den Grow nach seinem Startdatum fragt.
    Aus einem Jahr wird ein Bucket von zwölf Stunden — und ein paar Stunden Messdaten
    ergaben **einen** Punkt. Aus einem Punkt zeichnet kein Diagramm eine Linie: die Kurve
    war unsichtbar, während die Zeitachse sich über ein Jahr spannte und die übrigen
    Kurven zusammenschob.

    Der Test vergleicht beide Endpunkte gegeneinander, statt eine Punktzahl zu behaupten:
    **dass die Kurven dasselbe Raster benutzen, ist die eigentliche Zusage** — sie liegen
    im selben Diagramm übereinander.
    """
    now = datetime.now(UTC)
    start = now - timedelta(hours=5)
    committed_session.add_all(
        [
            Measurement(
                time=start + timedelta(minutes=10 * i),
                sensor_id=grow[type_id],
                grow_id=grow["grow_id"],
                zone_id=grow["zone_id"],
                sensor_type_id=type_id,
                value=value,
                unit="",
            )
            for i in range(30)
            for type_id, value in (("temperature", 25.0), ("humidity", 60.0))
        ]
    )
    await committed_session.commit()

    await client.post(
        "/api/v1/metrics/recompute",
        json={
            "grow_id": grow["grow_id"],
            "start": start.isoformat(),
            "end": now.isoformat(),
            "step_minutes": 10,
        },
    )

    kennzahl = (
        await client.get(
            "/api/v1/metrics/series",
            params={"grow_id": grow["grow_id"], "metric": "vpd", "range": "entire"},
        )
    ).json()
    messwert = (
        await client.get(
            "/api/v1/measurements/series",
            params={
                "grow_id": grow["grow_id"],
                "sensor_type_id": "temperature",
                "range": "entire",
            },
        )
    ).json()

    assert len(kennzahl["points"]) > 1, "aus einem Punkt wird keine Linie"
    # Beide Endpunkte muessen im selben Groessenbereich landen — nicht Punkt fuer Punkt
    # gleich (die Kennzahl beginnt eine Messung spaeter), aber nicht um Faktoren daneben.
    assert len(kennzahl["points"]) >= len(messwert["points"]) / 2


async def test_recompute_with_an_inverted_window_is_refused(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    now = datetime.now(UTC)
    response = await client.post(
        "/api/v1/metrics/recompute",
        json={
            "grow_id": grow["grow_id"],
            "start": now.isoformat(),
            "end": (now - timedelta(hours=1)).isoformat(),
        },
    )
    assert response.status_code == 422


async def test_unknown_metric_is_refused(client: AsyncClient, grow: dict[str, str]) -> None:
    response = await client.get(
        "/api/v1/metrics/series", params={"grow_id": grow["grow_id"], "metric": "quatsch"}
    )
    assert response.status_code == 422


async def test_endpoints_are_in_the_schema(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in ("/api/v1/metrics/current", "/api/v1/metrics/series", "/api/v1/metrics/recompute"):
        assert path in paths
