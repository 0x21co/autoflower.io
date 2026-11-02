"""Phasenüberwachung (WP-089, Spec §12, §21, §23).

**Die Ansicht geht von der Phase aus, nicht von den Messwerten.** Das ist der ganze
Unterschied zum Dashboard — und der Grund, aus dem sie einen Zustand kennt, den eine
Liste der Messwerte nicht kennen kann: eine Grösse, für die die Phase einen Zielbereich
vorschreibt und für die es **keinen Sensor** gibt.

Alles wird über die API aufgebaut, nicht über eine Session nebenher. Eine offene
Test-Session neben laufenden API-Aufrufen bringt beim Aufräumen einen Deadlock zwischen
`TRUNCATE` und dem noch gehaltenen Lesesperren — aufgetreten beim Bau dieser Datei.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.seed import seed_phase_templates
from tests.conftest import ensure_sensor_types

BLUETE: dict[str, Any] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    "temperature_night": {"min": 19.0, "target": 21.0, "max": 23.0},
    "humidity": {"min": 45.0, "target": 52.0, "max": 60.0},
    "co2": {"min": 400.0, "target": 800.0, "max": 1200.0},
}
LICHT_12_12 = {"on": "08:00", "off": "20:00", "ramp_min": 15}

# **Tageslicht als Messwert, nicht als Uhrzeit.**
#
# `temperature` hat ein Tagband (22–27) und ein Nachtband (19–23). Welches gilt, haengt am
# Lichtzustand — und der kommt ohne Lichtsensor aus dem Plan oben, also aus der Uhrzeit,
# zu der der Test zufaellig laeuft. Ein Test mit 24 °C ist damit tagsueber gruen und nach
# 20 Uhr rot. Genau das ist am 2026-09-02 um 22:14 passiert.
#
# Eine PPFD-Messung schlaegt den Plan. Jeder Test, der Temperatur gegen ihren Zielbereich
# prueft, sagt damit ausdruecklich, ob er Tag oder Nacht meint, statt es dem Zeitpunkt des
# Laufs zu ueberlassen. Dasselbe Mittel benutzt der Abschnitt „Tag und Nacht" weiter unten.
TAGESLICHT = 800.0


@pytest.fixture
async def typen(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    await committed_session.commit()


@pytest.fixture
async def vorlagen(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    await seed_phase_templates(committed_session)
    await committed_session.commit()


async def _grow(
    client: AsyncClient,
    *,
    messwerte: dict[str, float] | None = None,
    alter_s: float = 0.0,
    mit_phase: bool = True,
    targets: dict[str, Any] | None = None,
) -> str:
    grow = (await client.post("/api/v1/grows", json={"name": "Überwacht", "plant_count": 2})).json()
    grow_id = str(grow["id"])

    if mit_phase:
        phase = await client.post(
            f"/api/v1/grows/{grow_id}/phases",
            json={
                "name": "Blüte",
                "ordinal": 0,
                "planned_days": 21,
                "targets": targets if targets is not None else BLUETE,
                "light_schedule": LICHT_12_12,
            },
        )
        assert phase.status_code == 201, phase.text
        await client.post(
            f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phase.json()["id"]}
        )

    zeitpunkt = datetime.now(UTC) - timedelta(seconds=alter_s)
    for sensor_type, value in (messwerte or {}).items():
        angelegt = await client.post(
            "/api/v1/sensors",
            json={"grow_id": grow_id, "sensor_type_id": sensor_type, "name": sensor_type},
        )
        assert angelegt.status_code == 201, angelegt.text
        eingespeist = await client.post(
            "/api/v1/measurements",
            json={
                "measurements": [
                    {
                        "sensor_id": angelegt.json()["id"],
                        "value": value,
                        "timestamp": zeitpunkt.isoformat(),
                    }
                ]
            },
        )
        assert eingespeist.json()["accepted"] == 1, eingespeist.text
    return grow_id


async def _hole(client: AsyncClient, grow_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/monitoring/{grow_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def _groesse(body: dict[str, Any], quantity: str) -> dict[str, Any]:
    return next(item for item in body["quantities"] if item["quantity"] == quantity)


# ── Die Ampel ───────────────────────────────────────────────────────────────────


async def test_everything_inside_the_range_is_green(client: AsyncClient, typen: None) -> None:
    grow_id = await _grow(
        client, messwerte={"temperature": 24.0, "humidity": 52.0, "ppfd": TAGESLICHT}
    )
    body = await _hole(client, grow_id)
    assert body["overall"] == "ok"
    assert body["out_of_range"] == []


async def test_a_single_deviation_turns_the_light_yellow(client: AsyncClient, typen: None) -> None:
    """**Das, was direkt sichtbar sein soll**: die Feuchte läuft weg, und man sieht es
    oben, ohne die Liste durchzugehen."""
    grow_id = await _grow(
        client, messwerte={"temperature": 24.0, "humidity": 68.0, "ppfd": TAGESLICHT}
    )
    body = await _hole(client, grow_id)

    assert body["overall"] == "warning"
    assert body["out_of_range"] == ["humidity"]
    assert "Luftfeuchte" in body["summary"]

    feuchte = _groesse(body, "humidity")
    assert feuchte["state"] == "above"
    assert feuchte["deviation"] == pytest.approx(8.0)
    assert feuchte["position"] == 1.0


async def test_too_low_is_reported_as_below(client: AsyncClient, typen: None) -> None:
    grow_id = await _grow(client, messwerte={"humidity": 30.0})
    feuchte = _groesse(await _hole(client, grow_id), "humidity")
    assert feuchte["state"] == "below"
    assert feuchte["deviation"] == pytest.approx(15.0)


async def test_the_position_shows_where_in_the_range_a_value_sits(
    client: AsyncClient, typen: None
) -> None:
    """Für den Balken in der Anzeige: 0 ist die untere Grenze, 1 die obere."""
    grow_id = await _grow(client, messwerte={"humidity": 52.5})
    feuchte = _groesse(await _hole(client, grow_id), "humidity")
    assert feuchte["position"] == pytest.approx(0.5)


async def test_without_a_phase_nothing_is_claimed(client: AsyncClient, typen: None) -> None:
    """Ohne Phase gibt es keine Zielbereiche — dann wird nicht gegen erfundene Werte
    gemessen (§12)."""
    grow_id = await _grow(client, mit_phase=False)
    body = await _hole(client, grow_id)
    assert body["overall"] == "unknown"
    assert body["quantities"] == []


# ── Der Zustand, den das Dashboard nicht kennt ──────────────────────────────────


async def test_a_range_without_a_sensor_is_named(client: AsyncClient, typen: None) -> None:
    """**Der eigentliche Zweck dieser Ansicht.**

    Die Phase schreibt einen CO₂-Bereich vor, es gibt keinen CO₂-Sensor. In einer Liste
    der Messwerte taucht CO₂ gar nicht auf — der Zielbereich sieht dann aus wie einer,
    der eingehalten wird.
    """
    grow_id = await _grow(
        client, messwerte={"temperature": 24.0, "humidity": 52.0, "ppfd": TAGESLICHT}
    )
    body = await _hole(client, grow_id)

    assert "co2" in body["without_sensor"]
    assert _groesse(body, "co2")["state"] == "no_sensor"
    assert "fehlt noch ein Sensor" in body["summary"]


async def test_vpd_is_assessed_from_fresh_temperature_and_humidity(
    client: AsyncClient, typen: None
) -> None:
    grow_id = await _grow(
        client,
        messwerte={"temperature": 24.0, "humidity": 52.0},
        targets={"vpd": {"min": 1.0, "target": 1.4, "max": 1.8}},
    )
    body = await _hole(client, grow_id)
    vpd = _groesse(body, "vpd")
    assert vpd["state"] == "ok"
    assert vpd["value"] == pytest.approx(1.432, abs=0.02)
    assert vpd["unit"] == "kpa"
    assert vpd["sensor_id"] is None
    assert vpd["measured_at"] is not None
    assert "vpd" not in body["without_sensor"]


async def test_vpd_missing_input_is_not_called_a_missing_vpd_sensor(
    client: AsyncClient, typen: None
) -> None:
    grow_id = await _grow(
        client,
        messwerte={"temperature": 24.0},
        targets={"vpd": {"min": 1.0, "target": 1.4, "max": 1.8}},
    )
    body = await _hole(client, grow_id)
    vpd = _groesse(body, "vpd")
    assert vpd["state"] == "no_input"
    assert vpd["value"] is None
    assert vpd["unit"] == "kpa"
    assert "vpd" not in body["without_sensor"]


async def test_stale_humidity_does_not_produce_current_vpd(
    client: AsyncClient, typen: None
) -> None:
    grow_id = await _grow(
        client,
        messwerte={"humidity": 52.0},
        alter_s=3600,
        targets={"vpd": {"min": 1.0, "target": 1.4, "max": 1.8}},
    )
    sensor = await client.post(
        "/api/v1/sensors",
        json={"grow_id": grow_id, "sensor_type_id": "temperature", "name": "Luft"},
    )
    assert sensor.status_code == 201, sensor.text
    measurement = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {
                    "sensor_id": sensor.json()["id"],
                    "value": 24.0,
                    "timestamp": datetime.now(UTC).isoformat(),
                }
            ]
        },
    )
    assert measurement.json()["accepted"] == 1, measurement.text
    assert _groesse(await _hole(client, grow_id), "vpd")["state"] == "no_input"


async def test_a_missing_sensor_is_not_counted_twice_in_the_summary(
    client: AsyncClient, typen: None
) -> None:
    """**Der Fehler, den WP-303 behebt.** „2 von 3 Messgrössen liegen im Zielbereich. Eine
    weitere ist ohne Sensor." zählte dieselbe fehlende Grösse zweimal: einmal versteckt im
    Nenner „3", einmal ausdrücklich danach — niemand konnte den Satz nachrechnen. In diesem
    Zweig (kein Wert ausserhalb des Bandes, mindestens einer `ok`) ist jede tatsächlich
    beurteilte Grösse ohnehin `ok`, also entfällt das Verhältnis zugunsten einer Aussage,
    die stimmt, statt eine zu sein, die sich nicht nachrechnen lässt."""
    grow_id = await _grow(
        client, messwerte={"temperature": 24.0, "humidity": 52.0, "ppfd": TAGESLICHT}
    )
    body = await _hole(client, grow_id)

    assert "co2" in body["without_sensor"]
    assert " von " not in body["summary"], f"Verhältnis-Zahl noch drin: {body['summary']!r}"
    assert "Alle 2 gemessenen Zielgrößen liegen im Zielbereich." in body["summary"]
    assert "Für eine weitere Zielgröße fehlt noch ein Sensor." in body["summary"]


async def test_a_stale_value_is_not_passed_off_as_current(client: AsyncClient, typen: None) -> None:
    """Einen veralteten Wert als „in Ordnung" zu zeigen wäre die gefährlichere Lüge."""
    grow_id = await _grow(client, messwerte={"temperature": 24.0}, alter_s=3600)
    body = await _hole(client, grow_id)
    assert _groesse(body, "temperature")["state"] == "stale"
    assert body["overall"] == "unknown"


async def test_a_stale_value_next_to_an_ok_one_is_named_on_its_own(
    client: AsyncClient, typen: None
) -> None:
    """WP-303: bis hierhin verschwand ein veralteter Wert im überarbeiteten Zweig spurlos
    im (fehlerhaften) Nenner „X von Y" — weder als `ok` noch mit eigener Erklärung. Jetzt
    bekommt er, wie „ohne Sensor", einen eigenen, ausdrücklichen Satz."""
    grow_id = await _grow(client, messwerte={"temperature": 24.0, "ppfd": TAGESLICHT})
    angelegt = await client.post(
        "/api/v1/sensors", json={"grow_id": grow_id, "sensor_type_id": "humidity", "name": "h"}
    )
    assert angelegt.status_code == 201, angelegt.text
    alt = datetime.now(UTC) - timedelta(seconds=3600)
    eingespeist = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {"sensor_id": angelegt.json()["id"], "value": 52.0, "timestamp": alt.isoformat()}
            ]
        },
    )
    assert eingespeist.json()["accepted"] == 1, eingespeist.text

    body = await _hole(client, grow_id)
    assert _groesse(body, "humidity")["state"] == "stale"
    assert body["overall"] == "ok"
    assert "Für eine Zielgröße liegt der letzte Messwert zu lange zurück." in body["summary"]


# ── Der Satz, den das Dashboard oben hinschreibt (WP-144) ───────────────────────


@pytest.mark.parametrize(
    ("messwerte", "mit_phase"),
    [
        ({"temperature": 24.0, "humidity": 52.0, "ppfd": TAGESLICHT}, True),  # ok
        ({"temperature": 24.0, "humidity": 68.0, "ppfd": TAGESLICHT}, True),  # warning
        ({}, False),  # unknown, keine Phase
    ],
)
async def test_the_summary_is_a_sentence_in_every_state(
    client: AsyncClient, typen: None, messwerte: dict[str, float], mit_phase: bool
) -> None:
    """**`summary` steht seit WP-144 allein oben auf dem Dashboard**, nicht mehr nur als
    Unterzeile der Überwachung.

    Damit ist es kein Zählvermerk mehr („3 ausserhalb: …"), sondern die Antwort, wegen
    der jemand die Seite überhaupt öffnet — und die liest ein Laie in einer halben
    Minute nur, wenn sie ein ganzer Satz ist. Der Test prüft die Form, nicht den
    Wortlaut: eine spätere Umformulierung soll frei bleiben, ein Rückfall in Stichworte
    nicht.
    """
    grow_id = await _grow(client, messwerte=messwerte, mit_phase=mit_phase)
    summary = (await _hole(client, grow_id))["summary"]

    assert summary.endswith("."), f"kein ganzer Satz: {summary!r}"
    # Eine Ziffer am Anfang ist erlaubt („2 von 3 Messgrössen liegen …"), ein
    # kleingeschriebenes Stichwort nicht („keine laufende Phase — …", der alte Wortlaut).
    assert summary[0].isupper() or summary[0].isdigit(), f"beginnt klein: {summary!r}"
    # Keine Code-Bezeichner, keine Paragrafen, keine API-Pfade (Spec §110): der Satz geht
    # an einen Laien.
    assert "§" not in summary
    assert "_" not in summary


# ── Tag und Nacht ───────────────────────────────────────────────────────────────


async def test_at_night_the_night_range_applies(client: AsyncClient, typen: None) -> None:
    """21 °C ist der Nacht-Zielwert — und genau der löste vor WP-088 einen Alarm aus.

    Dunkel wird hier über einen **Lichtsensor** hergestellt und nicht über die Uhr: eine
    Messung schlägt den Plan, und der Test hängt damit nicht daran, wann er läuft.
    """
    grow_id = await _grow(client, messwerte={"temperature": 21.0, "ppfd": 0.0})
    body = await _hole(client, grow_id)

    assert body["light"]["lights_on"] is False
    assert "gemessen" in body["light"]["description"]
    temperatur = _groesse(body, "temperature")
    assert temperatur["target_min"] == 19.0
    assert temperatur["state"] == "ok"


async def test_by_day_the_same_value_is_too_cold(client: AsyncClient, typen: None) -> None:
    grow_id = await _grow(client, messwerte={"temperature": 21.0, "ppfd": 800.0})
    body = await _hole(client, grow_id)

    assert body["light"]["lights_on"] is True
    temperatur = _groesse(body, "temperature")
    assert temperatur["target_min"] == 22.0
    assert temperatur["state"] == "below"


async def test_the_night_entry_is_never_a_row_of_its_own(client: AsyncClient, typen: None) -> None:
    """`temperature_night` ist eine Schreibweise im Template, keine Messgrösse."""
    grow_id = await _grow(client, messwerte={"temperature": 21.0, "ppfd": 0.0})
    body = await _hole(client, grow_id)
    assert all(item["quantity"] != "temperature_night" for item in body["quantities"])


# ── Herkunft aus der Vorlage ────────────────────────────────────────────────────


async def test_the_view_says_which_recipe_the_grow_follows(
    client: AsyncClient, vorlagen: None
) -> None:
    """„Bin ich Automatik oder nicht, in welcher Phase" — ohne das ist eine Zahl nur
    eine Zahl."""
    grow = (await client.post("/api/v1/grows", json={"name": "Automatik", "plant_count": 2})).json()
    angewandt = await client.post(
        f"/api/v1/phase-templates/autoflower-standard/apply/{grow['id']}",
        json={"replace": True},
    )
    assert angewandt.json()["ok"], angewandt.text

    phasen = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    await client.post(
        f"/api/v1/grows/{grow['id']}/phases/activate", json={"phase_id": phasen[1]["id"]}
    )

    body = await _hole(client, str(grow["id"]))
    assert body["phase"]["name"] == "Keimling"
    assert body["phase"]["day"] == 1
    assert body["phase"]["cultivar_type"] == "autoflower"
    assert body["phase"]["template_name"] == "Automatik · Standard"


async def test_an_unknown_grow_is_a_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/monitoring/gibtsnicht")).status_code == 404


# ── Der liefernde Sensor, fuer den Datenfluss in den Messdetails (WP-270) ───────


async def test_a_measured_quantity_names_its_sensor(client: AsyncClient, typen: None) -> None:
    """`sensor_id` ist der Anschluss an `GET /nodes/traffic/overview` — ohne ihn muesste

    das Frontend selbst raten, welcher Sensor eine Groesse liefert."""
    grow_id = await _grow(client, messwerte={"temperature": 24.0})
    sensoren = (await client.get("/api/v1/sensors", params={"grow_id": grow_id})).json()
    sensor_id = next(s["id"] for s in sensoren if s["sensor_type_id"] == "temperature")

    body = await _hole(client, grow_id)
    assert _groesse(body, "temperature")["sensor_id"] == sensor_id


async def test_a_quantity_without_a_sensor_names_none(client: AsyncClient, typen: None) -> None:
    grow_id = await _grow(client, messwerte={"temperature": 24.0})
    body = await _hole(client, grow_id)
    assert _groesse(body, "co2")["sensor_id"] is None
    assert _groesse(body, "co2")["node_id"] is None
