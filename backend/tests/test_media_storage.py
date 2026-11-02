"""Die Bildablage (ADR-0009).

Zwei Dinge werden hier geprüft, und beide sind der Grund, warum es diese Schicht gibt:
die **Formaterkennung am Inhalt** und die **Reihenfolge** von Datei und Datenbankzeile.
Die Endpunkte stehen in `test_api_images.py`.
"""

from __future__ import annotations

import struct
import zlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.config import Mode, Settings
from media.models import ImageFormat
from media.storage import ImageRejectedError, ImageStore, build_store, probe_format, resolve_root


def png(width: int = 4, height: int = 3) -> bytes:
    """Ein gültiges PNG, von Hand gebaut — ohne Bildbibliothek, wie die Ablage selbst."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + bytes([200, 100, 50] * width) for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def jpeg(width: int = 12, height: int = 7) -> bytes:
    """Genug JPEG, um Format und Größe zu tragen: SOI, ein APP0- und ein SOF0-Segment."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, height, width, 3) + b"\x00" * 9
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def store(tmp_path: Path, *, max_mb: float = 10.0, timezone: str = "UTC") -> ImageStore:
    return ImageStore(
        Settings(
            _env_file=None,
            mode=Mode.SIMULATION,
            media_root=tmp_path / "media",
            max_image_mb=max_mb,
            timezone=timezone,
        )
    )


# ── Format am Inhalt, nicht an der Endung ─────────────────────────────────────


def test_png_is_recognised_with_its_size() -> None:
    result = probe_format(png(64, 48))
    assert result.image_format is ImageFormat.PNG
    assert (result.width, result.height) == (64, 48)


def test_jpeg_is_recognised_with_its_size() -> None:
    result = probe_format(jpeg(320, 240))
    assert result.image_format is ImageFormat.JPEG
    assert (result.width, result.height) == (320, 240)


def test_webp_is_recognised() -> None:
    data = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"VP8 " + b"\x00" * 10 + struct.pack("<HH", 200, 150)
    result = probe_format(data)
    assert result.image_format is ImageFormat.WEBP
    assert (result.width, result.height) == (200, 150)


def test_a_text_file_named_like_a_picture_is_refused() -> None:
    """**Der Kern der Prüfung.** Eine Dateiendung ist eine Behauptung des Absenders, und
    ein `Content-Type` ebenso — beides ist frei wählbar. Die ersten Bytes sind es nicht.
    """
    with pytest.raises(ImageRejectedError) as error:
        probe_format(b"das ist kein Bild, heisst aber bild.png")
    assert "Inhalt" in str(error.value)


def test_a_valid_picture_without_readable_dimensions_is_still_accepted() -> None:
    """Die Abmessungen sind ein Nebenprodukt und **dürfen fehlen**.

    Ein Parser, der an einer Nebeninformation scheitert und deswegen die Aufnahme
    verwirft, wäre die falsche Strenge — das Bild ist gültig, nur seine Größe ist
    hier nicht ablesbar.
    """
    result = probe_format(b"\xff\xd8\xff" + b"\x00" * 4)
    assert result.image_format is ImageFormat.JPEG
    assert result.width is None


# ── Grenzen ───────────────────────────────────────────────────────────────────


def test_a_picture_over_the_limit_is_refused_with_both_numbers(tmp_path: Path) -> None:
    """„Zu gross" ohne Zahlen lässt den Absender raten."""
    with pytest.raises(ImageRejectedError) as error:
        store(tmp_path, max_mb=1.0).check_size(b"x" * (2 * 1024 * 1024))
    text = str(error.value)
    assert "2.0 MB" in text
    assert "1 MB" in text


def test_the_limit_comes_from_the_configuration(tmp_path: Path) -> None:
    """Grenzen werden in diesem Projekt nie hartcodiert (Spec §6)."""
    data = b"x" * (2 * 1024 * 1024)
    with pytest.raises(ImageRejectedError):
        store(tmp_path, max_mb=1.0).check_size(data)
    store(tmp_path, max_mb=5.0).check_size(data)  # dasselbe Bild, andere Grenze: nimmt an


def test_an_empty_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ImageRejectedError):
        store(tmp_path).check_size(b"")


# ── Pfade ─────────────────────────────────────────────────────────────────────


def test_the_path_comes_from_id_and_date_only(tmp_path: Path) -> None:
    """**Kein Pfad kommt von aussen.** Ein mitgeschickter Dateiname wäre ein Ausbruch
    aus dem Verzeichnis mit Ansage."""
    path = store(tmp_path).relative_path(
        "abc-123", datetime(2026, 8, 27, 14, 30, tzinfo=UTC), ImageFormat.JPEG
    )
    assert path == "2026/08/27/abc-123.jpeg"


def test_the_day_of_a_picture_is_local_time(tmp_path: Path) -> None:
    """„Die Bilder von gestern" meint den Kalendertag der Anlage, nicht den in UTC.

    In Mitteleuropa liegt sonst jede Aufnahme zwischen 22:00 und 24:00 im Verzeichnis des
    Folgetags — dieselbe Falle wie beim Lichtplan in WP-010.
    """
    moment = datetime(2026, 8, 27, 23, 30, tzinfo=UTC)
    berlin = store(tmp_path, timezone="Europe/Berlin").relative_path("x", moment, ImageFormat.PNG)
    assert berlin == "2026/08/28/x.png", "in Berlin ist es schon der 28."
    assert store(tmp_path).relative_path("x", moment, ImageFormat.PNG) == "2026/08/27/x.png"


# ── Schreiben, Löschen, Waisen ───────────────────────────────────────────────


def test_writing_creates_the_directory(tmp_path: Path) -> None:
    subject = store(tmp_path)
    subject.write("2026/08/27/a.png", png())
    assert subject.read("2026/08/27/a.png") == png()


def test_reading_a_missing_file_is_none_not_an_error(tmp_path: Path) -> None:
    """Der Endpunkt macht daraus 410 — „war da, ist weg" statt „gab es nie"."""
    assert store(tmp_path).read("2026/08/27/fehlt.png") is None


def test_discard_and_remove_tolerate_a_missing_file(tmp_path: Path) -> None:
    """Beide Richtungen der Reihenfolge aus ADR-0009 dürfen nicht an einer fehlenden
    Datei scheitern: ein liegengebliebenes Bild ist harmlos, ein Abbruch mitten im
    Löschen wäre eine Zeile ohne Datei."""
    subject = store(tmp_path)
    subject.discard("gibt/es/nicht.png")
    subject.remove("gibt/es/nicht.png")


def test_stored_files_is_empty_when_nothing_was_written(tmp_path: Path) -> None:
    """Ein frischer Clone hat kein Medien-Verzeichnis. Die Waisensuche darf daran nicht
    scheitern — sonst ist der erste Aufruf nach der Installation ein Fehler."""
    assert store(tmp_path).stored_files() == set()


def test_stored_files_lists_relative_paths(tmp_path: Path) -> None:
    subject = store(tmp_path)
    subject.write("2026/08/27/a.png", png())
    subject.write("2026/08/28/b.png", png())
    assert subject.stored_files() == {"2026/08/27/a.png", "2026/08/28/b.png"}


# ── resolve_root / build_store (WP-515) ─────────────────────────────────────────


def test_resolve_root_is_the_internal_media_root_by_default(settings: Settings) -> None:
    root, problem = resolve_root(settings, datetime.now(UTC))
    assert root == settings.media_root
    assert problem == ""


def test_resolve_root_fails_like_the_backup_target_without_a_stick(settings: Settings) -> None:
    """Kein stilles Ausweichen (WP-515, dieselbe Haltung wie `backup_target`): ist USB
    gewählt und kein Stick da, gibt es keine Wurzel, sondern einen Grund."""
    ziel_usb = settings.model_copy(update={"media_target": "usb"})
    root, problem = resolve_root(ziel_usb, datetime.now(UTC))
    assert root is None
    assert problem


def test_build_store_is_none_when_the_target_is_unreachable(settings: Settings) -> None:
    ziel_usb = settings.model_copy(update={"media_target": "usb"})
    subject, problem = build_store(ziel_usb, datetime.now(UTC))
    assert subject is None
    assert problem
