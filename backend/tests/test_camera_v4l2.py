"""USB-Kamera ueber V4L2 (`drivers/camera_v4l2.py`, Spec §26).

Dieselbe Aufteilung wie bei `ffmpeg` in `test_timelapse.py` (ADR-0010): Fehlerpfade, die
keine Hardware brauchen, laufen immer. Ein echter Aufnahme-Test braucht ein Video4Linux2-
Geraet, das dem Testcontainer durchgereicht wurde — ohne das (der Normalfall in CI)
ueberspringt er sich selbst, statt vorzutaeuschen, er habe geprueft.
"""

from __future__ import annotations

import os
import shutil

import pytest

from core.clock import FrozenClock
from core.errors import ConfigurationError, DriverError
from drivers.camera_v4l2 import V4L2Camera
from media.camera import CameraDriver
from media.storage import probe_format

# Ueberschreibbar, falls das Geraet unter einem anderen Pfad haengt. Im Container legt
# der Hub sich den Knoten seit WP-091 selbst an (`device_cgroup_rules` in
# docker-compose.yml); dieser Test hier prueft den festen Pfad.
_TEST_DEVICE = os.environ.get("MOTHERPLANT_TEST_CAMERA_DEVICE", "/dev/video0")


def _device_available() -> bool:
    return (
        shutil.which("v4l2-ctl") is not None
        and os.path.exists(_TEST_DEVICE)
        and os.access(_TEST_DEVICE, os.R_OK | os.W_OK)
    )


needs_camera = pytest.mark.skipif(
    not _device_available(),
    reason=f"kein Kamera-Geraet unter {_TEST_DEVICE} (device_cgroup_rules gesetzt?)",
)


def build(**config: object) -> V4L2Camera:
    return V4L2Camera("cam-1", dict(config), FrozenClock())


# ── Vertrag, ohne Hardware ──────────────────────────────────────────────────────


def test_the_v4l2_camera_satisfies_the_protocol() -> None:
    assert isinstance(build(device="/dev/video0"), CameraDriver)


def test_missing_device_is_a_configuration_error() -> None:
    """`device` ist Pflicht (Spec §26) — ohne ihn weiss der Treiber nicht, wen er fragen soll."""
    with pytest.raises(ConfigurationError):
        build()


async def test_connecting_to_a_missing_device_is_a_driver_error() -> None:
    camera = build(device="/dev/does-not-exist-motherplant-test")
    with pytest.raises(DriverError, match="existiert nicht"):
        await camera.connect()


async def test_capturing_without_connecting_is_an_error() -> None:
    """Derselbe Vertrag wie bei jedem anderen Treiber: erst verbinden."""
    with pytest.raises(DriverError):
        await build(device="/dev/video0").capture()


async def test_warmup_frames_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ohne Vorlauf liefert eine kalte Webcam ein schwarzes Bild (WP-072).

    Geprueft wird der Aufruf, nicht das Bild: ob `--stream-skip` beim Geraet ankommt,
    laesst sich ohne Hardware nur hier feststellen — und genau diese Zeile ist beim
    ersten Anlauf des Treibers vergessen worden.
    """
    gesehen: list[tuple[str, ...]] = []

    async def fake(*args: str, **kwargs: object) -> object:
        gesehen.append(args)

        class Process:
            returncode = 0

            async def communicate(self) -> tuple[bytes, bytes]:
                return b"", b""

        return Process()

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake)
    camera = build(device="/dev/null", warmup_frames=7)
    await camera.connect()
    with pytest.raises(DriverError):
        # Scheitert erst an der leeren Datei — der Aufruf ist da schon passiert.
        await camera.capture()

    assert any("--stream-skip=7" in arg for args in gesehen for arg in args)


async def test_warmup_default_is_not_zero() -> None:
    """Die Vorgabe traegt den Schutz, nicht erst eine ausdrueckliche Konfiguration."""
    camera = build(device="/dev/video0")
    assert camera._warmup >= 10  # noqa: SLF001 — die Vorgabe ist genau das Pruefziel


async def test_v4l2_ctl_missing_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ohne das Systempaket `v4l-utils` soll die Meldung das sagen, nicht `FileNotFoundError`."""

    async def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("v4l2-ctl")

    monkeypatch.setattr("asyncio.create_subprocess_exec", missing)
    # /dev/null existiert und ist lese-/schreibbar wie jedes echte Kamera-Geraet —
    # `connect()` prueft nur das, `v4l2-ctl` wird ja gerade durch `missing` ersetzt.
    camera = build(device="/dev/null")
    await camera.connect()
    with pytest.raises(DriverError, match="v4l-utils"):
        await camera.capture()


# ── Mit echter Hardware ──────────────────────────────────────────────────────────


@needs_camera
async def test_a_real_capture_produces_a_valid_jpeg() -> None:
    """Am Inhalt geprueft, wie der Endpunkt es tut (ADR-0009) — kein Vertrauen auf `Frame.width`."""
    camera = build(device=_TEST_DEVICE, width=640, height=480)
    await camera.connect()
    frame = await camera.capture()

    probe = probe_format(frame.data)
    assert probe.image_format.value == "jpeg"
    assert probe.width == 640
    assert probe.height == 480
