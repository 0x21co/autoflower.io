"""`StreamHub` — Verteiler der Live-Ansicht (WP-261, ADR-0030).

Geprueft wird nicht der HTTP-Endpunkt (dafuer `test_api_cameras.py` und
`test_api_ingest.py`), sondern die drei Entscheidungen dieses Moduls:

1. Ein neuer Betrachter bekommt sofort das juengste bekannte Bild, statt auf das
   naechste zu warten.
2. Ohne Betrachter wird nichts aufgehoben — kein Speicher, keine lokale
   Aufnahmeschleife.
3. Ein zu langsamer Betrachter faellt hinter das juengste Bild zurueck, nie umgekehrt.
"""

from __future__ import annotations

import asyncio

from media.stream import StreamHub


async def test_a_new_viewer_immediately_gets_the_newest_known_frame() -> None:
    hub = StreamHub()
    await hub.veroeffentlichen("cam-canopy", b"erstes-bild")

    _abonnenten_id, warteschlange = await hub.abonnieren("cam-canopy")

    assert warteschlange.get_nowait() == b"erstes-bild"


async def test_a_viewer_without_a_prior_frame_waits() -> None:
    hub = StreamHub()

    _abonnenten_id, warteschlange = await hub.abonnieren("cam-canopy")

    assert warteschlange.empty()


async def test_a_published_frame_reaches_every_subscriber() -> None:
    hub = StreamHub()
    _id_a, a = await hub.abonnieren("cam-canopy")
    _id_b, b = await hub.abonnieren("cam-canopy")

    await hub.veroeffentlichen("cam-canopy", b"bild-1")

    assert a.get_nowait() == b"bild-1"
    assert b.get_nowait() == b"bild-1"


async def test_without_subscribers_nothing_is_kept() -> None:
    """Ein Edge Node, der weiter Bilder schickt, obwohl niemand mehr zusieht (der
    Zeitstempel laeuft erst kurz danach ab), soll dafuer keinen Zustand anhaeufen."""
    hub = StreamHub()

    await hub.veroeffentlichen("cam-canopy", b"niemand-sieht-zu")

    assert hub.betrachter("cam-canopy") == 0


async def test_unsubscribing_the_last_viewer_forgets_the_channel() -> None:
    hub = StreamHub()
    abonnenten_id, _warteschlange = await hub.abonnieren("cam-canopy")
    await hub.veroeffentlichen("cam-canopy", b"bild")

    uebrig = await hub.abbestellen("cam-canopy", abonnenten_id)

    assert uebrig == 0
    # Ein neuer Betrachter danach bekommt kein Standbild von vorhin mehr mit.
    _neue_id, neue_warteschlange = await hub.abonnieren("cam-canopy")
    assert neue_warteschlange.empty()


async def test_a_slow_viewer_falls_behind_the_newest_frame_not_ahead_of_it() -> None:
    hub = StreamHub()
    _abonnenten_id, warteschlange = await hub.abonnieren("cam-canopy")

    for nummer in range(5):
        await hub.veroeffentlichen("cam-canopy", f"bild-{nummer}".encode())

    gesehen = [warteschlange.get_nowait() for _ in range(warteschlange.qsize())]
    assert gesehen[-1] == b"bild-4", "das juengste Bild geht nie verloren"
    assert warteschlange.empty()


# ── Lokale Aufnahmeschleife (Kamera am Hub) ─────────────────────────────────────


async def test_a_local_loop_starts_once_and_stops_when_the_last_viewer_leaves() -> None:
    laeufe = 0
    beendet = asyncio.Event()

    async def schleife() -> None:
        nonlocal laeufe
        laeufe += 1
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            beendet.set()
            raise

    hub = StreamHub()
    id_a, _a = await hub.abonnieren_mit_lokalem_lauf("cam-canopy", schleife)
    id_b, _b = await hub.abonnieren_mit_lokalem_lauf("cam-canopy", schleife)
    await asyncio.sleep(0)  # der erste Task muss einmal anlaufen koennen

    assert laeufe == 1, "ein zweiter Betrachter derselben Kamera startet keine zweite Schleife"

    await hub.abbestellen("cam-canopy", id_a)
    assert not beendet.is_set(), "noch ein Betrachter da — die Schleife laeuft weiter"

    await hub.abbestellen("cam-canopy", id_b)
    await asyncio.wait_for(beendet.wait(), timeout=1)
