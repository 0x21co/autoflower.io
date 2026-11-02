"""Die Messwerte des Dashboards, nach Ort gruppiert (WP-164, Produktkonzept §8).

**Der Fehler, den diese Datei festhält:** die Grow-Startseite zeigte drei fest
verdrahtete Grössen — Temperatur, Luftfeuchte, VPD. Sie kannte keine Sensoren, nur diese
Liste. Ein neu angeschlossener Substratfeuchte-Sensor lieferte saubere Werte und war dort
unsichtbar, und ein zweiter Temperatursensor in einer anderen Zone hätte in derselben
Kachel gestanden wie der erste.

**Die Zone ist der tragende Begriff.** §8 nennt sie „a place of measurement inside a
grow": 21,4 °C im Raum und 25,2 °C im Bestand sind zur selben Zeit beide richtig. Was
ohne Ort dargestellt wird, ist irreführend, nicht bloss unvollständig.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import ensure_sensor_types


@pytest.fixture
async def types(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    await committed_session.commit()


def _grow(**overrides: Any) -> dict[str, Any]:
    return {"name": "Zonen-Grow", "plant_count": 2, "medium": "Erde", **overrides}


async def _messwert(
    client: AsyncClient,
    grow_id: str,
    quantity: str,
    value: float,
    zone_id: str | None,
) -> None:
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={
                "name": f"{zone_id or 'ohne Ort'} {quantity}",
                "sensor_type_id": quantity,
                "grow_id": grow_id,
                "zone_id": zone_id,
            },
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": value}]},
    )


async def _grow_mit_zonen(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                zones=[
                    {"key": "canopy", "name": "Canopy"},
                    {"key": "root_zone", "name": "Wurzelraum"},
                    {"key": "room", "name": "Raum"},
                ],
                **overrides,
            ),
        )
    ).json()
    zonen = {
        zone["key"]: zone["id"]
        for zone in (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()
    }
    return {"grow": grow, "zonen": zonen}


class TestGruppierung:
    async def test_dieselbe_groesse_an_zwei_orten_sind_zwei_werte(
        self, client: AsyncClient, types: None
    ) -> None:
        """Das Beispiel aus §22: Raum 21,4 °C und Bestand 25,2 °C sind beide richtig.

        Vorher hätte eine der beiden Zahlen die andere verdeckt.
        """
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])
        await _messwert(client, grow_id, "temperature", 21.4, aufbau["zonen"]["room"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        werte = {
            zone["key"]: {q["quantity"]: q["value"] for q in zone["quantities"]}
            for zone in body["zones"]
        }
        assert werte["canopy"]["temperature"] == pytest.approx(25.2)
        assert werte["room"]["temperature"] == pytest.approx(21.4)

    async def test_die_canopy_steht_vor_dem_wurzelraum_und_dem_raum(
        self, client: AsyncClient, types: None
    ) -> None:
        """Von der Pflanze nach aussen, nicht alphabetisch — die Frage lautet „wie ist es
        im Bestand?"."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 21.4, aufbau["zonen"]["room"])
        await _messwert(client, grow_id, "substrate_moisture", 42.0, aufbau["zonen"]["root_zone"])
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        assert [zone["key"] for zone in body["zones"]] == ["canopy", "root_zone", "room"]

    async def test_eine_zone_ohne_messwert_erscheint_nicht(
        self, client: AsyncClient, types: None
    ) -> None:
        """Eine leere Kachelreihe gäbe einen fehlenden Sensor als fehlenden Wert aus."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        assert [zone["key"] for zone in body["zones"]] == ["canopy"]

    async def test_ein_sensor_ohne_zone_bekommt_eine_eigene_gruppe_am_ende(
        self, client: AsyncClient, types: None
    ) -> None:
        """Ein Node meldet seine Sensoren selbst an — die haben noch keinen Ort. Ihn zu
        raten wäre eine Behauptung über einen Aufbau, den nur der Gärtner kennt; sie
        auszulassen hiesse, einen ankommenden Wert zu verschweigen (WP-161)."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])
        await _messwert(client, grow_id, "substrate_moisture", 15.7, None)

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        assert [zone["key"] for zone in body["zones"]] == ["canopy", None]
        ohne_ort = body["zones"][-1]
        assert ohne_ort["name"] is None
        assert [q["quantity"] for q in ohne_ort["quantities"]] == ["substrate_moisture"]

    async def test_ein_grow_ohne_sensoren_hat_keine_zonen_im_dashboard(
        self, client: AsyncClient
    ) -> None:
        grow = (await client.post("/api/v1/grows", json=_grow())).json()
        body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
        assert body["zones"] == []

    async def test_die_reihenfolge_innerhalb_einer_zone_ist_lesbar(
        self, client: AsyncClient, types: None
    ) -> None:
        """Temperatur, Feuchte und das daraus gerechnete VPD werden zusammen gelesen."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        canopy = aufbau["zonen"]["canopy"]
        await _messwert(client, grow_id, "substrate_moisture", 42.0, canopy)
        await _messwert(client, grow_id, "humidity", 57.8, canopy)
        await _messwert(client, grow_id, "temperature", 25.2, canopy)

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        zone = next(z for z in body["zones"] if z["key"] == "canopy")
        assert [q["quantity"] for q in zone["quantities"]] == [
            "temperature",
            "humidity",
            "vpd",
            "substrate_moisture",
        ]


class TestGerechneteGroessen:
    async def test_vpd_steht_in_der_zone_seiner_eingangswerte(
        self, client: AsyncClient, types: None
    ) -> None:
        """Das flache `metrics` verliert die Zone: bei zwei Zonen mit Klimasensoren
        überschreibt dort eine die andere. Die Engine rechnet je Zone."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])
        await _messwert(client, grow_id, "humidity", 57.8, aufbau["zonen"]["canopy"])
        await _messwert(client, grow_id, "substrate_moisture", 42.0, aufbau["zonen"]["root_zone"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        canopy = next(z for z in body["zones"] if z["key"] == "canopy")
        wurzelraum = next(z for z in body["zones"] if z["key"] == "root_zone")
        vpd = next(q for q in canopy["quantities"] if q["quantity"] == "vpd")
        assert vpd["derived"] is True
        assert vpd["value"] == pytest.approx(1.34, abs=0.05)
        assert "vpd" not in [q["quantity"] for q in wurzelraum["quantities"]]

    async def test_gemessene_werte_sind_nicht_als_gerechnet_ausgewiesen(
        self, client: AsyncClient, types: None
    ) -> None:
        """Für die Beurteilung macht es keinen Unterschied, für die Fehlersuche jeden."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        temperatur = body["zones"][0]["quantities"][0]
        assert temperatur["derived"] is False


class TestBeurteilung:
    async def test_ein_wert_ohne_zielbereich_ist_nicht_in_ordnung(
        self, client: AsyncClient, types: None
    ) -> None:
        """`measured`, nicht `ok` — „in Ordnung" wäre ein Urteil, das niemand gefällt
        hat (WP-161). Dasselbe Vokabular wie unter `/monitoring`."""
        aufbau = await _grow_mit_zonen(
            client,
            phases=[
                {
                    "name": "flowering",
                    "ordinal": 0,
                    "targets": {"temperature": {"min": 22, "target": 25, "max": 28}},
                }
            ],
        )
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 25.2, aufbau["zonen"]["canopy"])
        await _messwert(client, grow_id, "substrate_moisture", 42.0, aufbau["zonen"]["root_zone"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        zustand = {q["quantity"]: q["state"] for zone in body["zones"] for q in zone["quantities"]}
        assert zustand["temperature"] == "ok"
        assert zustand["substrate_moisture"] == "measured"

    async def test_ausserhalb_des_zielbereichs_steht_die_richtung(
        self, client: AsyncClient, types: None
    ) -> None:
        aufbau = await _grow_mit_zonen(
            client,
            phases=[
                {
                    "name": "flowering",
                    "ordinal": 0,
                    "targets": {"temperature": {"min": 22, "target": 25, "max": 28}},
                }
            ],
        )
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "temperature", 33.9, aufbau["zonen"]["canopy"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        assert body["zones"][0]["quantities"][0]["state"] == "above"


class TestFlacheListe:
    async def test_readings_nennt_den_namen_der_zone_nicht_nur_ihren_schluessel(
        self, client: AsyncClient, types: None
    ) -> None:
        """Der Schlüssel ist eine Verwaltungsangabe, der Name ist der Ort, den jemand
        kennt."""
        aufbau = await _grow_mit_zonen(client)
        grow_id = aufbau["grow"]["id"]
        await _messwert(client, grow_id, "substrate_moisture", 42.0, aufbau["zonen"]["root_zone"])

        body = (await client.get(f"/api/v1/grows/{grow_id}/dashboard")).json()
        reading = body["readings"][0]
        assert reading["zone"] == "root_zone"
        assert reading["zone_name"] == "Wurzelraum"
