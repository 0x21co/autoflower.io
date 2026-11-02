"""Kameraerkennung ohne Einrichtung (WP-091, Spec §26).

**Der Anlass war ein Praxisfall.** Eine Logitech BRIO hing am Rechner, `v4l2-ctl` war im
Image, die Gruppe `video` stand im Dockerfile — und die Anlage fand nichts, weil kein
Videogerät in den Container kam. Danach wurde die Kamera umgesteckt und war auch unter
ihrem alten Pfad nicht mehr zu finden.

Die Lehre steckt in einem Satz: **`/dev/video0` ist keine Eigenschaft der Kamera, sondern
eine Reihenfolge.** Der Kernel vergibt die Nummer beim Anstecken.

Deshalb speichert diese Anlage die **Identität** der Kamera (Hersteller, Modell,
Seriennummer, Knoten) und sucht den Pfad bei jeder Verbindung neu. Niemand muss einen
Gerätepfad kennen, eintragen oder nach einem Portwechsel korrigieren.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from drivers import camera_v4l2
from drivers.camera_v4l2 import _Node

BRIO_0 = _Node(
    node="video0", name="Logitech BRIO", major=81, minor=0, key="046d:085e:7AC013F9:0", index=0
)
BRIO_1 = _Node(
    node="video1", name="Logitech BRIO", major=81, minor=1, key="046d:085e:7AC013F9:1", index=1
)


def _am_geraet(
    monkeypatch: pytest.MonkeyPatch, *nodes: _Node, mit_bild: set[str] | None = None
) -> None:
    """Tut so, als hingen diese Kameras am Rechner."""
    monkeypatch.setattr(camera_v4l2, "_nodes", lambda: list(nodes))
    monkeypatch.setattr(camera_v4l2, "_ensure_node", lambda node: True)

    liefert = {"video0"} if mit_bild is None else mit_bild

    async def _formate(device: str) -> str:
        return "MJPG" if Path(device).name in liefert else "YUYV"

    monkeypatch.setattr(camera_v4l2, "_formats", _formate)


# ── sysfs lesen ─────────────────────────────────────────────────────────────────


def test_the_kernel_list_is_read_without_any_configuration(tmp_path: Path) -> None:
    """**Der Kern der Lösung.** `/sys/class/video4linux` ist in jedem Container sichtbar,
    ohne dass jemand etwas durchreicht. Damit weiss der Hub, was angeschlossen ist,
    bevor irgendwer etwas einträgt.
    """
    knoten = tmp_path / "video0"
    geraet = tmp_path / "usb" / "1-1" / "1-1:1.0"
    geraet.mkdir(parents=True)
    (knoten).mkdir()
    (knoten / "name").write_text("Logitech BRIO\n")
    (knoten / "dev").write_text("81:0\n")
    (knoten / "index").write_text("0\n")
    (knoten / "device").symlink_to(geraet)
    (geraet.parent / "idVendor").write_text("046d\n")
    (geraet.parent / "idProduct").write_text("085e\n")
    (geraet.parent / "serial").write_text("7AC013F9\n")

    original = camera_v4l2.SYSFS
    camera_v4l2.SYSFS = tmp_path
    try:
        (node,) = camera_v4l2._nodes()  # noqa: SLF001 — sysfs lesen ist das Prüfobjekt
    finally:
        camera_v4l2.SYSFS = original

    assert node.name == "Logitech BRIO"
    assert node.path == "/dev/video0"
    assert node.key == "046d:085e:7AC013F9:0"
    assert (node.major, node.minor) == (81, 0)


def test_a_camera_without_a_serial_falls_back_honestly(tmp_path: Path) -> None:
    """Billige Module haben oft keine Seriennummer. Dann tritt die Knotennummer an ihre
    Stelle — die Kennung ist damit nicht mehr portfest, und das ist ehrlicher als eine
    erfundene Eindeutigkeit."""
    knoten = tmp_path / "video0"
    geraet = tmp_path / "usb" / "1-1" / "1-1:1.0"
    geraet.mkdir(parents=True)
    knoten.mkdir()
    (knoten / "name").write_text("Billigcam\n")
    (knoten / "dev").write_text("81:0\n")
    (knoten / "device").symlink_to(geraet)
    (geraet.parent / "idVendor").write_text("1234\n")
    (geraet.parent / "idProduct").write_text("5678\n")

    original = camera_v4l2.SYSFS
    camera_v4l2.SYSFS = tmp_path
    try:
        (node,) = camera_v4l2._nodes()  # noqa: SLF001 — sysfs lesen ist das Prüfobjekt
    finally:
        camera_v4l2.SYSFS = original

    assert node.key == "1234:5678:video0:0"


def test_no_sysfs_is_an_empty_list_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_v4l2, "SYSFS", Path("/gibt/es/nicht"))
    assert camera_v4l2._nodes() == []  # noqa: SLF001 — sysfs lesen ist das Prüfobjekt


# ── Die Auswahl ─────────────────────────────────────────────────────────────────


async def test_the_camera_is_offered_by_name_not_by_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**Niemand soll wissen müssen, was ein Gerätepfad ist.**

    In der Oberfläche steht „Logitech BRIO" in einer Auswahlliste; gespeichert wird die
    Kennung, und der Pfad wird bei jeder Aufnahme neu gesucht.
    """
    _am_geraet(monkeypatch, BRIO_0)
    (kamera,) = await camera_v4l2.discover()

    assert kamera.name == "Logitech BRIO"
    assert kamera.usable
    assert kamera.config == {"camera": "046d:085e:7AC013F9:0"}
    assert "device" not in kamera.config, "kein Pfad in der gespeicherten Konfiguration"


async def test_metadata_nodes_are_named_but_not_offered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eine UVC-Webcam belegt mehrere Knoten; nur einer liefert Bilder.

    Der Rest wird **genannt**, nicht verschwiegen: „ist da, liefert aber kein Bild" ist
    eine Auskunft, „ist nicht da" wäre eine falsche.
    """
    _am_geraet(monkeypatch, BRIO_0, BRIO_1)
    gefunden = {item.config["camera"]: item for item in await camera_v4l2.discover()}

    assert gefunden["046d:085e:7AC013F9:0"].usable
    zweiter = gefunden["046d:085e:7AC013F9:1"]
    assert not zweiter.usable
    assert "Metadaten-Knoten" in (zweiter.note or "")
    assert zweiter.name == "Logitech BRIO (Knoten 1)"


async def test_a_node_the_hub_may_not_open_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fehlende Zugriffsrechte sehen sonst aus wie „keine Kamera"."""
    monkeypatch.setattr(camera_v4l2, "_nodes", lambda: [BRIO_0])
    monkeypatch.setattr(camera_v4l2, "_ensure_node", lambda node: False)

    (kamera,) = await camera_v4l2.discover()
    assert not kamera.usable
    assert "Zugriff" in (kamera.note or "")


# ── Der Portwechsel ─────────────────────────────────────────────────────────────


def test_the_same_camera_is_found_again_at_a_different_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**Der Fall, der dieses Paket ausgelöst hat.**

    Die Kamera wurde umgesteckt und heisst jetzt `/dev/video2`. Die Kennung ist
    dieselbe — Seriennummern wandern nicht mit dem Port.
    """
    umgesteckt = _Node(
        node="video2",
        name="Logitech BRIO",
        major=81,
        minor=2,
        key="046d:085e:7AC013F9:0",
        index=0,
    )
    monkeypatch.setattr(camera_v4l2, "_nodes", lambda: [umgesteckt])
    monkeypatch.setattr(camera_v4l2, "_ensure_node", lambda node: True)

    assert camera_v4l2._resolve("046d:085e:7AC013F9:0") == "/dev/video2"  # noqa: SLF001


def test_an_unplugged_camera_resolves_to_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_v4l2, "_nodes", list)
    assert camera_v4l2._resolve("046d:085e:7AC013F9:0") is None  # noqa: SLF001


async def test_the_driver_resolves_at_every_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    """**Nicht einmal beim Einrichten und dann nie wieder.**

    Genau darin liegt der Unterschied zu einem gespeicherten Pfad: wird die Kamera
    zwischen zwei Aufnahmen umgesteckt, findet die nächste sie trotzdem.
    """
    from core.clock import SystemClock

    pfade = iter(["/dev/video0", "/dev/video2"])
    monkeypatch.setattr(camera_v4l2, "_resolve", lambda key: next(pfade))
    # `os` direkt, nicht ueber das Treibermodul: dasselbe Objekt, aber mypy sieht einen
    # Import und keinen zufaelligen Modulzugriff.
    monkeypatch.setattr(os.path, "exists", lambda pfad: True)
    monkeypatch.setattr(os, "access", lambda pfad, modus: True)

    kamera = camera_v4l2.V4L2Camera("cam", {"camera": "046d:085e:7AC013F9:0"}, SystemClock())
    await kamera.connect()
    assert kamera._resolved == "/dev/video0"  # noqa: SLF001 — der gefundene Pfad ist das Prüfobjekt
    await kamera.connect()
    assert kamera._resolved == "/dev/video2", "beim zweiten Mal neu gesucht"  # noqa: SLF001


async def test_a_camera_that_is_gone_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.clock import SystemClock
    from core.errors import DriverError

    monkeypatch.setattr(camera_v4l2, "_resolve", lambda key: None)
    kamera = camera_v4l2.V4L2Camera("cam", {"camera": "weg"}, SystemClock())
    with pytest.raises(DriverError, match="nicht gefunden"):
        await kamera.connect()


def test_a_camera_without_any_selection_is_refused() -> None:
    from core.clock import SystemClock
    from core.errors import ConfigurationError

    with pytest.raises(ConfigurationError, match="keine Kamera ausgewaehlt"):
        camera_v4l2.V4L2Camera("cam", {}, SystemClock())


# ── Wenn nichts gefunden wird ───────────────────────────────────────────────────


def test_an_empty_result_explains_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    """Eine leere Liste sah aus wie „keine Kamera angeschlossen", während die Kamera am
    Rechner hing und nur der Hub sie nicht sehen durfte."""
    monkeypatch.setattr(camera_v4l2, "_nodes", list)
    hinweis = camera_v4l2.diagnose()
    assert hinweis is not None
    assert "device_cgroup_rules" in hinweis


def test_with_devices_present_there_is_no_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_v4l2, "_nodes", lambda: [BRIO_0])
    assert camera_v4l2.diagnose() is None


# ── Der Vertrag ─────────────────────────────────────────────────────────────────


def test_the_v4l2_plugin_offers_discovery() -> None:
    assert camera_v4l2.CAMERA.discover is not None


def test_the_simulation_plugin_does_not() -> None:
    """Optional, weil nicht jeder Treiber suchen kann: die Simulation hat nichts zu
    finden, eine IP-Kamera bräuchte einen Netzscan."""
    from drivers import camera_simulation

    assert camera_simulation.CAMERA.discover is None


# ── Der Endpunkt ────────────────────────────────────────────────────────────────


async def test_the_endpoint_offers_the_camera(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _am_geraet(monkeypatch, BRIO_0)
    body = (await client.get("/api/v1/cameras/available")).json()

    assert body["hint"] is None
    (kamera,) = body["cameras"]
    assert kamera["name"] == "Logitech BRIO"
    assert kamera["usable"] is True
    assert kamera["already_configured"] is False


async def test_an_already_configured_camera_is_marked(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst legt man sie zweimal an und wundert sich, dass beide Aufnahmen scheitern —
    eine UVC-Kamera erlaubt meist nur einen Nutzer gleichzeitig."""
    _am_geraet(monkeypatch, BRIO_0)
    grow = (await client.post("/api/v1/grows", json={"name": "Zelt", "plant_count": 1})).json()
    angelegt = await client.post(
        "/api/v1/cameras",
        json={
            "id": "cam-1",
            "name": "Cam",
            "grow_id": grow["id"],
            "driver_type": "v4l2",
            "driver_config": {"camera": BRIO_0.key},
        },
    )
    assert angelegt.status_code == 201, angelegt.text

    body = (await client.get("/api/v1/cameras/available")).json()
    assert body["cameras"][0]["already_configured"] is True


async def test_without_any_device_the_endpoint_says_what_to_do(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(camera_v4l2, "_nodes", list)
    body = (await client.get("/api/v1/cameras/available")).json()
    assert body["cameras"] == []
    assert "device_cgroup_rules" in body["hint"]


def test_private_device_directory_preserves_camera_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from motherplant_camera import discovery

    monkeypatch.setenv("MOTHERPLANT_CAMERA_DEVICE_ROOT", str(tmp_path))
    assert BRIO_0.path == str(tmp_path / "video0")
    assert BRIO_0.key == "046d:085e:7AC013F9:0"
    calls = []
    monkeypatch.setattr(os, "mknod", lambda *args: calls.append(args))
    assert discovery.ensure_node(BRIO_0)
    assert calls[0][0] == tmp_path / "video0"
    assert calls[0][2] == os.makedev(81, 0)


def test_present_camera_without_access_is_not_reported_as_unplugged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.errors import DriverError

    monkeypatch.setattr(camera_v4l2, "_nodes", lambda: [BRIO_0])
    monkeypatch.setattr(camera_v4l2, "_ensure_node", lambda node: False)
    with pytest.raises(DriverError, match="Kamera erkannt.*Zugriff"):
        camera_v4l2._resolve(BRIO_0.key)  # noqa: SLF001
