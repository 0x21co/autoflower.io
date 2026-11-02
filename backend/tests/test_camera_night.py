"""Nachtruhe der Kamera: in der Dunkelphase wird nicht aufgenommen (WP-105, Spec §26).

**Der Anlass ist ein Praxisfall des Benutzers:** eine Webcam ohne Infrarot liefert in der
Dunkelphase ein schwarzes Bild. Das kostet Platz, steht im Zeitraffer als Loch und macht
den Vergleich zweier Tage schlechter, statt ihn zu ergänzen.

**Der Fehler, den man hier einmal macht**, hat einen Namen: `start <= jetzt < end`. Für
22:00–06:00 ist das nie wahr, und die Nachtruhe hätte nie gegriffen — ausgerechnet im
Normalfall, denn eine Blüte fährt 12/12 und die Nacht liegt um Mitternacht.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from media.capture import in_night_window
from media.models import Camera

BERLIN = ZoneInfo("Europe/Berlin")


def kamera(**felder: Any) -> Camera:
    grund: dict[str, Any] = {
        "id": "cam-1",
        "name": "Zelt",
        "grow_id": "grow-1",
        "driver_type": "simulation",
        "driver_config": {},
        "enabled": True,
        "night_skip_enabled": True,
        "night_start": time(22, 0),
        "night_end": time(6, 0),
    }
    grund.update(felder)
    return Camera(**grund)


def um(stunde: int, minute: int = 0) -> datetime:
    """Ein Zeitpunkt in **Ortszeit**, wie ihn der Scheduler sieht."""
    return datetime(2026, 9, 2, stunde, minute, tzinfo=BERLIN)


# ── Das Fenster über Mitternacht ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("stunde", "erwartet"),
    [
        (23, True),  # nach dem Beginn, vor Mitternacht
        (2, True),  # nach Mitternacht, vor dem Ende
        (12, False),  # heller Mittag
        (21, False),  # kurz davor
        (7, False),  # kurz danach
    ],
)
def test_a_window_across_midnight_is_the_normal_case(stunde: int, erwartet: bool) -> None:
    """**Der Fall, an dem eine naive Prüfung scheitert.** 22:00–06:00 heisst nicht
    „zwischen 22 und 6 im Sinne von grösser und kleiner" — dazwischen liegt Mitternacht."""
    assert in_night_window(kamera(), um(stunde), BERLIN) is erwartet


@pytest.mark.parametrize(
    ("stunde", "erwartet"),
    [(1, False), (10, True), (13, True), (16, False)],
)
def test_a_window_within_one_day_also_works(stunde: int, erwartet: bool) -> None:
    """Ein Fenster ohne Mitternacht gibt es auch — etwa bei einer Kamera, die mittags
    gegen die Sonne steht."""
    kam = kamera(night_start=time(9, 0), night_end=time(15, 0))
    assert in_night_window(kam, um(stunde), BERLIN) is erwartet


# ── Die Ränder ──────────────────────────────────────────────────────────────────


def test_the_start_belongs_to_the_night_and_the_end_does_not() -> None:
    """**Beginn zählt dazu, Ende nicht.** Nur so ergeben 22:00–06:00 und 06:00–22:00
    zusammen genau einen Tag, ohne dass eine Minute zweimal gehört."""
    assert in_night_window(kamera(), um(22, 0), BERLIN) is True
    assert in_night_window(kamera(), um(6, 0), BERLIN) is False
    assert in_night_window(kamera(), um(5, 59), BERLIN) is True


# ── Aus heisst aus ──────────────────────────────────────────────────────────────


def test_switched_off_keeps_the_times() -> None:
    """**Aussetzen ohne Neueintippen** ist der Grund für den eigenen Schalter: die Zeiten
    bleiben stehen, nur die Wirkung ist weg."""
    kam = kamera(night_skip_enabled=False)
    assert in_night_window(kam, um(23), BERLIN) is False
    assert kam.night_start == time(22, 0), "die Zeiten bleiben erhalten"


def test_a_half_configured_window_never_swallows_a_picture() -> None:
    """Sollte die Datenbank verhindern (`camera_night_window_complete`). Wenn doch: keine
    Aufnahme zu unterdrücken ist der harmlosere der beiden Irrtümer."""
    assert in_night_window(kamera(night_end=None), um(23), BERLIN) is False
    assert in_night_window(kamera(night_start=None), um(23), BERLIN) is False


# ── Ortszeit, nicht UTC ─────────────────────────────────────────────────────────


def test_the_window_is_local_time_not_utc() -> None:
    """**Dieselbe Wahl wie bei `reference_hour`:** „ab 22 Uhr" heisst 22 Uhr vor Ort.

    Im Sommer liegt Berlin zwei Stunden vor UTC. 21:00 UTC ist also 23:00 in Berlin und
    damit Nachtruhe — wer in UTC prüft, nimmt genau dann auf.
    """
    utc_2100 = datetime(2026, 9, 2, 21, 0, tzinfo=ZoneInfo("UTC"))
    assert in_night_window(kamera(), utc_2100, BERLIN) is True

    utc_1900 = datetime(2026, 9, 2, 19, 0, tzinfo=ZoneInfo("UTC"))  # 21:00 in Berlin
    assert in_night_window(kamera(), utc_1900, BERLIN) is False


# ── Der Zeitplan hält sich daran ────────────────────────────────────────────────


async def test_nothing_is_due_during_the_night(session: Any) -> None:
    """**Die eigentliche Zusage:** eine fällige Intervallaufnahme unterbleibt in der
    Nachtruhe. Ohne diesen Test prüfte alles Vorige nur eine Hilfsfunktion."""
    from media.capture import due_kind
    from tests.test_capture import camera as baue_kamera
    from tests.test_capture import make_grow

    grow_id = await make_grow(session)
    kam = baue_kamera(grow_id, interval_minutes=10)
    kam.night_skip_enabled = True
    kam.night_start = time(22, 0)
    kam.night_end = time(6, 0)
    session.add(kam)
    await session.flush()

    nachts = datetime(2026, 8, 5, 23, 30, tzinfo=BERLIN)
    assert await due_kind(session, kam, nachts, BERLIN) is None, "keine Aufnahme in der Nacht"

    tags = datetime(2026, 8, 5, 12, 0, tzinfo=BERLIN)
    entscheidung = await due_kind(session, kam, tags, BERLIN)
    assert entscheidung is not None, "tagsüber wird wieder aufgenommen"


async def test_the_reference_picture_is_skipped_too(session: Any) -> None:
    """**Auch das Referenzbild.** Ein schwarzes Referenzbild ist der schlechtere
    Vergleichspunkt zwischen zwei Tagen, nicht der bessere — es sähe nur so aus, als wäre
    der Tag erfasst."""
    from media.capture import due_kind
    from tests.test_capture import camera as baue_kamera
    from tests.test_capture import make_grow

    grow_id = await make_grow(session)
    kam = baue_kamera(grow_id, reference_hour=23)
    kam.night_skip_enabled = True
    kam.night_start = time(22, 0)
    kam.night_end = time(6, 0)
    session.add(kam)
    await session.flush()

    assert await due_kind(session, kam, datetime(2026, 8, 5, 23, 5, tzinfo=BERLIN), BERLIN) is None


# ── Die Prüfung beim Einrichten ─────────────────────────────────────────────────


async def test_a_reference_hour_inside_the_night_is_refused(client: Any) -> None:
    """**Sonst entstünde nie ein Referenzbild**, und man merkt es erst nach Tagen an einer
    Lücke im Vergleich. Lieber jetzt eine klare Absage als später eine stille."""
    grow = (await client.post("/api/v1/grows", json={"name": "Zelt", "plant_count": 1})).json()
    antwort = await client.post(
        "/api/v1/cameras",
        json={
            "id": "cam-nacht",
            "name": "Zelt",
            "grow_id": grow["id"],
            "driver_type": "simulation",
            "reference_hour": 23,
            "night_skip_enabled": True,
            "night_start": "22:00",
            "night_end": "06:00",
        },
    )
    assert antwort.status_code == 422, antwort.text
    assert "Referenzstunde" in antwort.text


async def test_switching_the_night_on_without_times_is_refused(client: Any) -> None:
    """Ein Schalter ohne Zeiten hätte keine Wirkung — und sähe aus, als hätte er eine."""
    grow = (await client.post("/api/v1/grows", json={"name": "Zelt", "plant_count": 1})).json()
    antwort = await client.post(
        "/api/v1/cameras",
        json={
            "id": "cam-halb",
            "name": "Zelt",
            "grow_id": grow["id"],
            "driver_type": "simulation",
            "night_skip_enabled": True,
        },
    )
    assert antwort.status_code == 422, antwort.text


async def test_the_window_survives_switching_it_off_and_on(client: Any) -> None:
    """**Aussetzen ohne Neueintippen**: `night_skip_enabled = false` löscht die Zeiten
    nicht, und beim Wiedereinschalten stehen sie noch da."""
    grow = (await client.post("/api/v1/grows", json={"name": "Zelt", "plant_count": 1})).json()
    angelegt = await client.post(
        "/api/v1/cameras",
        json={
            "id": "cam-aus",
            "name": "Zelt",
            "grow_id": grow["id"],
            "driver_type": "simulation",
            "night_skip_enabled": True,
            "night_start": "22:00",
            "night_end": "06:00",
        },
    )
    assert angelegt.status_code == 201, angelegt.text

    aus = await client.patch("/api/v1/cameras/cam-aus", json={"night_skip_enabled": False})
    assert aus.status_code == 200, aus.text
    assert aus.json()["night_start"] == "22:00:00", "die Zeiten bleiben stehen"
    assert aus.json()["night_skip_enabled"] is False


async def test_moving_the_reference_hour_into_the_night_is_refused(client: Any) -> None:
    """**Gegen den Zustand danach geprüft**: die Änderung für sich sieht harmlos aus, das
    Ergebnis ist es nicht."""
    grow = (await client.post("/api/v1/grows", json={"name": "Zelt", "plant_count": 1})).json()
    await client.post(
        "/api/v1/cameras",
        json={
            "id": "cam-schieb",
            "name": "Zelt",
            "grow_id": grow["id"],
            "driver_type": "simulation",
            "reference_hour": 12,
            "night_skip_enabled": True,
            "night_start": "22:00",
            "night_end": "06:00",
        },
    )
    antwort = await client.patch("/api/v1/cameras/cam-schieb", json={"reference_hour": 2})
    assert antwort.status_code == 422, antwort.text
