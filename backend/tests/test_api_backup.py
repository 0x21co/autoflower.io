"""Backup einrichten über die Oberfläche (WP-463): Plan, USB-Aktionen, Restore-Bestätigung."""

from __future__ import annotations

from httpx import AsyncClient

PFAD = "/api/v1/settings/backup"


async def test_the_plan_is_saved_and_takes_effect(client: AsyncClient) -> None:
    antwort = await client.put(
        PFAD,
        json={
            "enabled": True,
            "cron": "30 2 * * 1-5",
            "keep": 5,
            "target": "internal",
            "media": False,
        },
    )
    assert antwort.status_code == 200, antwort.text
    uebersicht = (await client.get(PFAD)).json()
    assert uebersicht["plan"]["cron"] == "30 2 * * 1-5"
    assert uebersicht["plan"]["keep"] == 5
    assert uebersicht["next_run"] is not None, "bei Cron kennt die Anlage den nächsten Termin"


async def test_an_invalid_cron_is_refused_and_not_stored(client: AsyncClient) -> None:
    antwort = await client.put(
        PFAD, json={"enabled": True, "cron": "61 * * * *", "keep": 3, "target": "internal"}
    )
    assert antwort.status_code == 422
    assert "Minute" in antwort.text
    assert (await client.get(PFAD)).json()["plan"]["cron"] != "61 * * * *"


async def test_usb_without_the_host_service_is_reported_not_offered(client: AsyncClient) -> None:
    """Ohne Host-Dienst (Cloud, oder nicht installiert) gibt es keine USB-Verwaltung."""
    usb = (await client.get(PFAD)).json()["usb"]
    assert usb["available"] is False
    antwort = await client.post(PFAD + "/usb", json={"action": "format", "device": "/dev/sdb"})
    assert antwort.status_code == 409


async def test_usb_target_without_a_stick_is_an_error_not_a_silent_fallback(
    client: AsyncClient,
) -> None:
    await client.put(PFAD, json={"enabled": True, "cron": None, "keep": 3, "target": "usb"})
    uebersicht = (await client.get(PFAD)).json()
    assert uebersicht["directory"] is None
    assert uebersicht["target_problem"]
    ergebnis = (await client.post(PFAD + "/run")).json()
    assert ergebnis["ok"] is False and ergebnis["error"]


async def test_media_target_is_saved_and_shown_in_the_overview(client: AsyncClient) -> None:
    """WP-515: derselbe Stick, eine Verwaltung — die Kamera-Wahl liegt in diesem Router."""
    uebersicht = (await client.get(PFAD)).json()
    assert uebersicht["media_target"] == "internal"

    antwort = await client.put(PFAD + "/media-target", json={"target": "usb"})
    assert antwort.status_code == 200, antwort.text
    assert antwort.json() == {"target": "usb"}
    uebersicht = (await client.get(PFAD)).json()
    assert uebersicht["media_target"] == "usb"


async def test_media_target_refuses_an_unknown_value(client: AsyncClient) -> None:
    antwort = await client.put(PFAD + "/media-target", json={"target": "s3"})
    assert antwort.status_code == 422


async def test_restore_needs_the_typed_confirmation(client: AsyncClient) -> None:
    antwort = await client.post(PFAD + "/restore", json={"key": "internal/x", "confirm": "ja"})
    assert antwort.status_code == 422
    unbekannt = await client.post(
        PFAD + "/restore", json={"key": "internal/x", "confirm": "WIEDERHERSTELLEN"}
    )
    assert unbekannt.status_code == 404


async def test_upload_accepts_only_backup_names(client: AsyncClient) -> None:
    antwort = await client.put(PFAD + "/upload/passwd", content=b"x")
    assert antwort.status_code == 422
