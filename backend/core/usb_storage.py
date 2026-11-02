"""Der USB-Datenträger für Backups — die Backend-Seite des Host-Dienstes (WP-463b).

Das Backend darf nichts formatieren oder einhängen (es läuft im Container). Das erledigt
`scripts/usb_agent.py` als root auf dem Host; dieses Modul **liest** dessen Stand
(`state.json`) und **schreibt Anforderungen** (`requests/<id>.json`). Der Austausch geht
über einen gemeinsamen Ordner, kein Netzwerk und kein Docker-Socket.

**Nur auf dem lokalen Gerät.** Ohne Host-Dienst gibt es keinen Stand — dann meldet
`status()` `available=False`, und die Oberfläche zeigt die USB-Verwaltung nicht an
(Cloud-Instanzen haben keinen Host-Dienst und keinen USB-Anschluss).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

STALE_AFTER = timedelta(seconds=30)
"""Ab wann ein Stand als „Dienst antwortet nicht" gilt. Der Dienst schreibt alle ~3 s."""

ACTIONS = frozenset({"format", "mount", "unmount"})


@dataclass(frozen=True, slots=True)
class UsbDevice:
    path: str
    model: str
    size_bytes: int
    prepared: bool
    mounted: bool
    formattable: bool
    reason: str | None
    free_bytes: int | None = None
    total_bytes: int | None = None
    contents: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class UsbStatus:
    available: bool
    """Ob der Host-Dienst antwortet. `False` heisst: keine USB-Verwaltung (Cloud, oder der
    Dienst ist nicht installiert/läuft nicht)."""
    reason: str | None = None
    missing_tools: list[str] = field(default_factory=list)
    devices: list[UsbDevice] = field(default_factory=list)
    operation: dict[str, Any] | None = None
    folder: str = "motherplant-backups"

    @property
    def mounted(self) -> UsbDevice | None:
        return next((device for device in self.devices if device.mounted), None)


def status(agent_dir: Path, now: datetime) -> UsbStatus:
    """Liest den Stand des Host-Dienstes. Wirft nie: jeder Fehler ist ein Zustand."""
    path = agent_dir / "state.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return UsbStatus(
            available=False,
            reason="Der USB-Dienst ist auf diesem Gerät nicht eingerichtet.",
        )
    except (OSError, ValueError) as error:
        return UsbStatus(available=False, reason=f"Stand des USB-Dienstes unlesbar: {error}")
    try:
        updated = datetime.fromisoformat(document["updated_at"])
    except (KeyError, ValueError):
        return UsbStatus(available=False, reason="Stand des USB-Dienstes ohne Zeitangabe.")
    if now - updated > STALE_AFTER:
        return UsbStatus(available=False, reason="Der USB-Dienst antwortet nicht mehr.")
    devices = [
        UsbDevice(
            path=str(item["path"]),
            model=str(item.get("model") or ""),
            size_bytes=int(item.get("size_bytes") or 0),
            prepared=bool(item.get("prepared")),
            mounted=bool(item.get("mounted")),
            formattable=bool(item.get("formattable")),
            reason=item.get("reason"),
            free_bytes=item.get("free_bytes"),
            total_bytes=item.get("total_bytes"),
            contents=list(item.get("contents") or []),
        )
        for item in document.get("devices", [])
    ]
    return UsbStatus(
        available=True,
        missing_tools=list(document.get("missing_tools") or []),
        devices=devices,
        operation=document.get("operation"),
        folder=str(document.get("folder") or "motherplant-backups"),
    )


def target_directory(agent_dir: Path, mount_dir: Path, now: datetime) -> tuple[Path | None, str]:
    """Wohin ein Backup auf den Stick geschrieben wird — oder warum nicht.

    `(Ordner, "")` bei Erfolg, `(None, Grund)` sonst. **Ohne Stick wird nicht ersatzweise
    intern gesichert**: wer USB gewählt hat, will die Kopie ausser Haus tragen können; ein
    stilles Ausweichen auf die interne Platte wäre genau das, was er nicht wollte.
    """
    state = status(agent_dir, now)
    if not state.available:
        return None, state.reason or "USB-Dienst nicht verfügbar."
    if state.mounted is None:
        return None, "Kein eingerichteter USB-Stick angeschlossen."
    folder = mount_dir / state.folder
    if not folder.is_dir():
        return None, f"Der Ordner {state.folder} auf dem USB-Stick fehlt."
    return folder, ""


def media_directory(agent_dir: Path, mount_dir: Path, now: datetime) -> tuple[Path | None, str]:
    """Wohin Kamerabilder auf denselben Stick geschrieben werden (WP-515).

    Ein Unterordner **neben** dem Backup-Ordner, nicht darin — ein Restore soll nicht
    plötzlich Bilder als Backup-Kandidaten sehen. Derselbe Datenträger, dieselbe
    Verwaltung (`target_directory`), dieselbe Haltung: kein Stick, kein stilles Ausweichen.
    """
    folder, reason = target_directory(agent_dir, mount_dir, now)
    if folder is None:
        return None, reason
    return folder / "kamera", ""


def low_space_message(state: UsbStatus, min_free_gb: float) -> str | None:
    """Ob der eingehängte Stick wenig Platz hat — für den Alarm, nicht für eine Blockade.

    `None`, wenn kein Stick eingehängt ist (nichts zu warnen) oder genug Platz frei ist.
    Bewusst unabhängig davon, wofür der Stick benutzt wird: Backup und Kamerabilder teilen
    sich denselben Platz, die Warnung gilt dem Datenträger, nicht einem der beiden.
    """
    device = state.mounted
    if device is None or device.free_bytes is None:
        return None
    free_gb = device.free_bytes / 1024**3
    if free_gb >= min_free_gb:
        return None
    return (
        f"USB-Stick „{device.model or device.path}“: nur noch {free_gb:.1f} GB frei "
        f"(Warnschwelle {min_free_gb:g} GB)."
    )


def request(agent_dir: Path, action: str, device: str) -> str:
    """Legt eine Anforderung für den Host-Dienst ab und gibt ihre Kennung zurück."""
    if action not in ACTIONS:
        raise ValueError(f"Unbekannte Aktion: {action}")
    request_id = uuid.uuid4().hex
    directory = agent_dir / "requests"
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f"{request_id}.tmp"
    temporary.write_text(
        json.dumps({"action": action, "device": device, "at": datetime.now(UTC).isoformat()}),
        encoding="utf-8",
    )
    # Der Dienst liest nur `*.json`; erst das Umbenennen macht die Anforderung sichtbar.
    temporary.replace(directory / f"{request_id}.json")
    return request_id


def result(agent_dir: Path, request_id: str) -> dict[str, Any] | None:
    """Das Ergebnis einer Anforderung, oder `None`, solange sie läuft."""
    if not (len(request_id) == 32 and all(char in "0123456789abcdef" for char in request_id)):
        return None
    try:
        return json.loads((agent_dir / "results" / f"{request_id}.json").read_text("utf-8"))  # type: ignore[no-any-return]
    except (OSError, ValueError):
        return None
