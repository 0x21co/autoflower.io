"""Der geteilte USB-Stick für Backup und Kamerabilder (WP-515).

Deckt genau das ab, was mit WP-515 neu dazukam: den Kamera-Unterordner
(`media_directory`) und die Platz-Warnung (`low_space_message`). Die übrige Logik
(`status`, `target_directory`) läuft schon länger und wird hier nur soweit mitbenutzt,
wie die neuen Funktionen sie brauchen.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from core import usb_storage
from core.usb_storage import UsbDevice, UsbStatus


def _device(**overrides: object) -> UsbDevice:
    base: dict[str, object] = {
        "path": "/dev/sda1",
        "model": "SanDisk",
        "size_bytes": 16_000_000_000,
        "prepared": True,
        "mounted": True,
        "formattable": True,
        "reason": None,
        "free_bytes": 2 * 1024**3,
        "total_bytes": 16 * 1024**3,
    }
    base.update(overrides)
    return UsbDevice(**base)  # type: ignore[arg-type]


# ── low_space_message ──────────────────────────────────────────────────────────


def test_low_space_message_is_none_without_a_mounted_stick() -> None:
    state = UsbStatus(available=True, devices=[])
    assert usb_storage.low_space_message(state, min_free_gb=1.0) is None


def test_low_space_message_is_none_with_enough_space() -> None:
    state = UsbStatus(available=True, devices=[_device(free_bytes=5 * 1024**3)])
    assert usb_storage.low_space_message(state, min_free_gb=1.0) is None


def test_low_space_message_names_the_device_and_the_threshold() -> None:
    knapp = _device(model="Intenso", free_bytes=int(0.4 * 1024**3))
    state = UsbStatus(available=True, devices=[knapp])

    message = usb_storage.low_space_message(state, min_free_gb=1.0)

    assert message is not None
    assert "Intenso" in message
    assert "0.4 GB" in message
    assert "1 GB" in message


def test_low_space_message_ignores_an_unmounted_device() -> None:
    """Nur der eingehängte Stick zählt — ein zweiter, nicht eingehängter mit wenig
    Platz darf keine Warnung auslösen, die niemand einordnen kann."""
    state = UsbStatus(
        available=True,
        devices=[_device(path="/dev/sdb1", mounted=False, free_bytes=int(0.1 * 1024**3))],
    )
    assert usb_storage.low_space_message(state, min_free_gb=1.0) is None


# ── media_directory ─────────────────────────────────────────────────────────────


def _schreibe_stand(agent_dir: Path, now: datetime) -> None:
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "state.json").write_text(
        json.dumps(
            {
                "updated_at": now.isoformat(),
                "devices": [
                    {
                        "path": "/dev/sda1",
                        "mounted": True,
                        "prepared": True,
                        "formattable": True,
                    }
                ],
                "folder": "motherplant-backups",
            }
        ),
        encoding="utf-8",
    )


def test_media_directory_is_a_subfolder_next_to_the_backup_folder(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    mount_dir = tmp_path / "usb"
    (mount_dir / "motherplant-backups").mkdir(parents=True)
    now = datetime(2026, 9, 27, tzinfo=UTC)
    _schreibe_stand(agent_dir, now)

    folder, reason = usb_storage.media_directory(agent_dir, mount_dir, now)

    assert reason == ""
    assert folder == mount_dir / "motherplant-backups" / "kamera"


def test_media_directory_fails_like_backup_without_a_stick(tmp_path: Path) -> None:
    """Kein stilles Ausweichen (dieselbe Haltung wie `target_directory` fürs Backup):
    ohne Stick gibt es keinen Ordner, sondern einen Grund."""
    folder, reason = usb_storage.media_directory(
        tmp_path / "agent", tmp_path / "usb", datetime.now(UTC)
    )
    assert folder is None
    assert reason
