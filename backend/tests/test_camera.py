"""Kamera-Abstraktion und Simulationskamera (Spec §26, §49).

Die Endpunkte stehen in `test_api_cameras.py`, die Zeitplan-Entscheidung in
`test_capture.py`. Hier geht es um den Treibervertrag und darum, dass die
Simulationskamera ein Bild liefert, das sich **verändert** — ein Simulationsbild, das
immer gleich aussieht, kann weder ein Timelapse noch Computer Vision (§27) prüfen.
"""

from __future__ import annotations

import struct
import zlib
from datetime import UTC, datetime, timedelta

import pytest

from core.clock import FrozenClock
from core.errors import ConfigurationError, DriverError
from drivers.camera_simulation import SimulationCamera
from media.camera import CameraDriver, CameraPlugin, CameraRegistry, Frame
from media.storage import probe_format


def build(clock: FrozenClock, **config: object) -> SimulationCamera:
    return SimulationCamera("cam-1", dict(config), clock)


# ── Vertrag ───────────────────────────────────────────────────────────────────


async def test_the_simulation_camera_satisfies_the_protocol() -> None:
    assert isinstance(build(FrozenClock()), CameraDriver)


async def test_capturing_without_connecting_is_an_error() -> None:
    """Derselbe Vertrag wie bei Gerätetreibern: erst verbinden."""
    with pytest.raises(DriverError):
        await build(FrozenClock()).capture()


async def test_disconnect_is_idempotent() -> None:
    camera = build(FrozenClock())
    await camera.connect()
    await camera.disconnect()
    await camera.disconnect()
    assert camera.connected is False


# ── Das Bild ──────────────────────────────────────────────────────────────────


async def test_the_picture_is_a_valid_png_of_the_configured_size() -> None:
    """Geprüft wird es so, wie der Endpunkt es prüft: **am Inhalt** (ADR-0009)."""
    camera = build(FrozenClock(), width=64, height=48)
    await camera.connect()
    frame = await camera.capture()

    probe = probe_format(frame.data)
    assert probe.image_format.value == "png"
    assert (probe.width, probe.height) == (64, 48)


async def test_the_green_area_grows_over_the_days() -> None:
    """**Das ist der Zweck der Simulationskamera.**

    Computer Vision (§27) soll später „die Canopy-Fläche ist in sieben Tagen um 17 %
    gestiegen" messen können. Dafür muss die Fläche im Simulationsbild wirklich
    wachsen — sonst prüft der Test von §27 nichts.

    Verglichen werden grüne Bildzeilen, nicht die Dateigröße: ein komprimiertes PNG
    kann bei mehr Inhalt kleiner werden.
    """
    clock = FrozenClock(datetime(2026, 8, 1, 12, tzinfo=UTC))
    camera = build(clock, grow_days=30, started_at="2026-08-01")
    await camera.connect()

    first = _green_rows(await camera.capture())
    clock.advance(timedelta(days=20).total_seconds())
    later = _green_rows(await camera.capture())

    assert later > first * 1.5, f"{first} → {later} Zeilen Canopy"


async def test_the_brightness_follows_the_time_of_day() -> None:
    """Sonst sieht ein Timelapse aus wie ein Standbild, und eine falsche Reihenfolge
    fällt nicht auf."""
    frames = []
    for hour in (12, 0):
        camera = build(
            FrozenClock(datetime(2026, 8, 1, hour, tzinfo=UTC)),
            width=16,
            height=16,
            started_at="2026-08-01",
        )
        await camera.connect()
        frames.append((await camera.capture()).data)

    assert frames[0] != frames[1], "Mittag und Mitternacht sehen gleich aus"


async def test_a_camera_that_should_fail_fails() -> None:
    """`fail=true` ist für die Fehlerpfade (§36) da.

    **Kein leeres Bild als Ersatz:** ein schwarzes Rechteck in einem Timelapse ist
    schlimmer als eine Lücke, weil es wie eine Aufnahme aussieht.
    """
    camera = build(FrozenClock(), fail=True)
    await camera.connect()
    with pytest.raises(DriverError):
        await camera.capture()


def _green_rows(frame: Frame) -> int:
    """Zählt die Bildzeilen, die als Canopy gezeichnet sind."""
    data = frame.data
    index = 8
    width = height = 0
    pixels = b""
    while index < len(data):
        length = struct.unpack(">I", data[index : index + 4])[0]
        kind = data[index + 4 : index + 8]
        body = data[index + 8 : index + 8 + length]
        if kind == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            pixels = zlib.decompress(body)
        index += 12 + length

    stride = width * 3 + 1
    green = 0
    for row in range(height):
        start = row * stride + 1
        red, grn, blue = pixels[start], pixels[start + 1], pixels[start + 2]
        if grn > red and grn > blue:
            green += 1
    return green


# ── Register ──────────────────────────────────────────────────────────────────


def test_the_registry_finds_the_simulation_camera() -> None:
    registry = CameraRegistry()
    registry.discover()
    assert "simulation" in registry.available()
    assert registry.errors() == (), "ein Geraetetreiber ohne CAMERA ist kein Fehler"


def test_the_registry_finds_the_obsbot_tail_air_driver_and_marks_it_remote_and_ptz() -> None:
    """WP-548: eine PTZ-faehige Edge-Kamera (z. B. per USB/UVC) — wie `edge`, aber
    zusaetzlich PTZ-faehig."""
    registry = CameraRegistry()
    registry.discover()
    assert "obsbot_tail_air_srt" in registry.available()
    plugin = registry.require("obsbot_tail_air_srt")
    assert plugin.remote is True
    assert plugin.ptz is True


async def test_the_obsbot_tail_air_driver_never_captures() -> None:
    """Liefert wie jede Edge-Kamera von sich aus — `capture()` hat hier nichts zu
    liefern (wie bei `EdgeCamera`)."""
    from drivers.camera_obsbot_tail_air_srt import EdgePtzCamera

    camera = EdgePtzCamera("cam-1", {}, FrozenClock())
    with pytest.raises(DriverError):
        await camera.capture()


def test_a_device_driver_without_a_camera_is_not_an_error() -> None:
    """`drivers/` hält beide Arten (ADR-0003). Die Register dürfen sich nicht
    gegenseitig als kaputt melden — genau das ist beim Bauen passiert:
    `GET /devices/drivers` meldete `drivers.camera_simulation` als „kein PLUGIN
    definiert".
    """
    from devices.registry import DriverRegistry

    devices = DriverRegistry()
    devices.discover()
    assert devices.errors() == ()
    assert "simulation" in devices


def test_an_unknown_camera_driver_names_what_exists() -> None:
    registry = CameraRegistry()
    registry.discover()
    with pytest.raises(ConfigurationError) as error:
        registry.create("gopro", "cam-1", {}, FrozenClock())
    assert "gopro" in str(error.value)


def test_registering_twice_is_refused_unless_replacing() -> None:
    registry = CameraRegistry()
    plugin = CameraPlugin(driver_type="x", factory=SimulationCamera)
    registry.register(plugin)
    with pytest.raises(ConfigurationError):
        registry.register(plugin)
    registry.register(plugin, replace=True)
