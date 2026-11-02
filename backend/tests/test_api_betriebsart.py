"""Betriebsart: beobachtet die Anlage nur, oder steuert sie auch? (WP-147)

**Vom Benutzer angestossen:** Steuergeräte bedeuten Relais, Kabel und Arbeit am Strom.
Viele wollen die Plattform nur als Monitor benutzen — für die ist alles Gerätespezifische
im Weg, und es muss sich abschalten lassen.

**Der Test, auf den es ankommt, ist der letzte in dieser Datei.** Ausblenden darf nichts
laufen lassen: wer die Steuerung abschaltet, während eine Automation auf Stufe 3 arbeitet,
bekäme sonst eine Anlage, die weiter schaltet und deren Bedienung verschwunden ist. Das
wäre schlimmer als der Zustand vorher.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from core.database import Database

PFAD = "/api/v1/settings/betriebsart"


async def _grow(client: AsyncClient, *, autonomie: int = 0) -> str:
    grow = (await client.post("/api/v1/grows", json={"name": "Betrieb", "plant_count": 1})).json()
    grow_id = str(grow["id"])
    if autonomie:
        await client.patch(f"/api/v1/grows/{grow_id}", json={"autonomy_level": autonomie})
    return grow_id


async def test_the_default_is_monitoring_only(client: AsyncClient) -> None:
    """**Die Vorgabe ist „nur beobachten".**

    Das ist die Produktentscheidung und nicht bloss ein Startwert: eine neue Anlage
    braucht keine Hardware, um nützlich zu sein, und wer Geräte anschliesst, entscheidet
    sich dafür ausdrücklich.
    """
    body = (await client.get(PFAD)).json()
    assert body["geraetesteuerung"] is False


async def test_switching_on_and_off_persists(client: AsyncClient) -> None:
    """Der Wert überlebt den Aufruf — er steht in `app_setting`, nicht im Prozess."""
    an = (await client.put(PFAD, json={"geraetesteuerung": True})).json()
    assert an["geraetesteuerung"] is True
    assert (await client.get(PFAD)).json()["geraetesteuerung"] is True

    aus = (await client.put(PFAD, json={"geraetesteuerung": False})).json()
    assert aus["geraetesteuerung"] is False
    assert (await client.get(PFAD)).json()["geraetesteuerung"] is False


async def test_turning_it_on_leaves_grows_alone(client: AsyncClient) -> None:
    """Einschalten ist harmlos: es erlaubt etwas, es tut nichts.

    Besonders setzt es **keine** Autonomiestufe hoch — wer Geräte anschliesst, hat damit
    noch nicht entschieden, dass die Anlage selbst schalten darf (§3).
    """
    grow_id = await _grow(client)
    await client.put(PFAD, json={"geraetesteuerung": True})
    grow = (await client.get(f"/api/v1/grows/{grow_id}")).json()
    assert grow["autonomy_level"] == 0


async def test_turning_it_off_stops_every_automation(client: AsyncClient) -> None:
    """**Der eigentliche Grund für dieses Paket.**

    Ausblenden darf nichts laufen lassen. Ein Grow auf Stufe 3 wird beim Abschalten auf 0
    gesetzt, und die Antwort sagt, wie viele es waren — damit die Oberfläche es melden
    kann, statt es geschehen zu lassen.
    """
    laufend = await _grow(client, autonomie=3)
    ruhig = await _grow(client, autonomie=0)
    await client.put(PFAD, json={"geraetesteuerung": True})

    antwort = (await client.put(PFAD, json={"geraetesteuerung": False})).json()

    assert antwort["geraetesteuerung"] is False
    assert antwort["grows_zurueckgesetzt"] == 1, "nur der aktive Grow zählt"
    assert (await client.get(f"/api/v1/grows/{laufend}")).json()["autonomy_level"] == 0
    assert (await client.get(f"/api/v1/grows/{ruhig}")).json()["autonomy_level"] == 0


async def test_turning_it_off_keeps_the_devices(client: AsyncClient) -> None:
    """**Abschalten heisst „ich benutze das nicht", nicht „das gab es nie".**

    Ein Gerät samt Verlauf wegzuwerfen, weil jemand einen Schalter umlegt, wäre ein
    Datenverlust ohne Rückfrage — dieselbe Zurückhaltung wie beim Stilllegen statt Löschen
    eines Sensors (WP-041a). Wer die Steuerung später wieder einschaltet, findet alles vor.
    """
    grow_id = await _grow(client)
    await client.put(PFAD, json={"geraetesteuerung": True})
    angelegt = await client.post(
        "/api/v1/devices",
        json={
            "id": "luefter-1",
            "name": "Abluft",
            "grow_id": grow_id,
            "type": "fan",
            "driver_type": "simulation",
            "driver_config": {},
        },
    )
    assert angelegt.status_code in (200, 201), angelegt.text

    await client.put(PFAD, json={"geraetesteuerung": False})

    danach = (await client.get("/api/v1/devices")).json()
    assert any(eintrag["id"] == "luefter-1" for eintrag in danach), "Gerät wurde entfernt"


async def test_operator_cannot_change_betriebsart(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    """**WP-504.** Der Schalter zwingt anlagenweit jeden Grow auf Autonomie-Level 0 — eine
    Einrichtungsentscheidung wie `/ai-mode` oder `/safety`, nicht Alltag. `operator` darf
    schalten, aber nicht die Betriebsart ändern.
    """
    from auth.models import Role
    from auth.service import create_user
    from tests.test_auth import GUT, NOW, guarded_client

    await create_user(committed_session, name="operator", password=GUT, role=Role.OPERATOR, now=NOW)
    await committed_session.commit()
    client = await guarded_client(settings, clean_database)
    try:
        await client.post("/api/v1/auth/login", json={"name": "operator", "password": GUT})
        antwort = await client.put(PFAD, json={"geraetesteuerung": True})
        assert antwort.status_code == 403, antwort.text
    finally:
        await client.aclose()


async def test_admin_can_change_betriebsart(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    """Gegenprobe zu `test_operator_cannot_change_betriebsart`: `admin` darf weiterhin."""
    from auth.models import Role
    from auth.service import create_user
    from tests.test_auth import GUT, NOW, guarded_client

    await create_user(committed_session, name="admin", password=GUT, role=Role.ADMIN, now=NOW)
    await committed_session.commit()
    client = await guarded_client(settings, clean_database)
    try:
        await client.post("/api/v1/auth/login", json={"name": "admin", "password": GUT})
        antwort = await client.put(PFAD, json={"geraetesteuerung": True})
        assert antwort.status_code == 200, antwort.text
    finally:
        await client.aclose()
