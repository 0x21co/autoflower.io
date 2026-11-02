#!/usr/bin/env python3
"""Host-Dienst für den USB-Backup-Datenträger (WP-463b).

**Warum es diesen Dienst gibt.** Das Backend läuft im Container und darf keine Datenträger
formatieren oder einhängen — und soll es auch nicht: `privileged` für den ganzen Stack wäre
ein viel zu grosser Preis für eine Funktion, die man einmal im Jahr braucht. Dieser Dienst
läuft als root **auf dem Host**, ist klein (nur Standardbibliothek) und tut genau vier Dinge:

1. **Erkennen:** welche USB-Datenträger stecken (`lsblk`), und schreibt das nach
   `<spool>/state.json` (alle paar Sekunden).
2. **Einhängen:** ein Datenträger mit der Kennung `MOTHERPLANT` (FAT32) wird unter
   `/srv/motherplant-usb` eingehängt — dort sieht ihn der Container (`rslave`-Bind-Mount).
3. **Einrichten (formatieren):** auf Anforderung aus `<spool>/requests/<id>.json` — die
   Partitionstabelle wird neu geschrieben, eine FAT32-Partition `MOTHERPLANT` angelegt.
4. **Auswerfen:** aushängen, damit der Stick gefahrlos gezogen werden kann.

**FAT32, weil der Stick auch an einem fremden Rechner lesbar sein muss** — der Notfall
(„der lokale Host ist tot, ich hole das Backup an einem anderen Rechner", `docs/BETRIEB.md`
10.3) ist der Anlass. Preis: eine Datei darf höchstens 4 GiB gross sein.

**Was er nie tut** (der Kern dieses Dienstes, geprüft in `scripts/usb_agent_check.py`):

* Nur Datenträger mit Transport `usb` und Typ `disk` sind überhaupt Kandidaten. Die
  Systemplatte (NVMe/SATA) taucht nicht auf.
* Ein Datenträger, dessen Partition unter `/`, `/boot`, `/home`, `/var`, `/usr` oder als
  Swap eingehängt ist, wird **nie** formatiert — auch nicht auf Anforderung.
* Es wird nur formatiert, was **jetzt** per `lsblk` als USB-Datenträger sichtbar ist; der
  Gerätename aus der Anforderung wird gegen diese Liste geprüft, nie blind benutzt.
* Kein `shell=True`; jede Anforderung ist eine Datei mit einer 32-stelligen Hex-Kennung.

Aufruf: `usb_agent.py run` (Dauerbetrieb, systemd), `usb_agent.py once` (ein Durchlauf,
zum Ausprobieren). Konfiguration per Umgebung: `MOTHERPLANT_USB_SPOOL`,
`MOTHERPLANT_USB_MOUNT`, `MOTHERPLANT_USB_INTERVAL_S`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LABEL = "MOTHERPLANT"
"""Kennung der FAT32-Partition. Höchstens 11 Zeichen, Grossbuchstaben (FAT-Regel)."""

BACKUP_FOLDER = "motherplant-backups"
"""Unterordner auf dem Stick. Das Backend schreibt nur dort hinein."""

SPOOL = Path(os.environ.get("MOTHERPLANT_USB_SPOOL", "/var/lib/motherplant-usb-agent"))
MOUNT = Path(os.environ.get("MOTHERPLANT_USB_MOUNT", "/srv/motherplant-usb"))
INTERVAL_S = float(os.environ.get("MOTHERPLANT_USB_INTERVAL_S", "3"))

PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")

PROTECTED = ("/", "/boot", "/boot/efi", "/home", "/var", "/usr", "/etc", "/opt", "[SWAP]")
"""Einhängepunkte, die einen Datenträger unantastbar machen. `/` steht exakt und als Präfix
aller anderen — geprüft wird auf Gleichheit oder `<punkt>/…`, nie auf blosses „beginnt mit /"."""

REMOVABLE_MOUNT_PREFIXES = ("/media/", "/run/media/", "/mnt/")
"""Dort hängen Desktop und Hand gerne Sticks ein; vor dem Formatieren wird ausgehängt."""

TOOLS = ("lsblk", "sfdisk", "wipefs", "mkfs.vfat", "mount", "umount")


@dataclass(slots=True)
class Disk:
    path: str
    name: str
    model: str
    serial: str
    size_bytes: int
    transport: str
    partitions: list[dict[str, Any]] = field(default_factory=list)
    mountpoints: list[str] = field(default_factory=list)


def run(command: list[str], *, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    """Führt einen Befehl **ohne Shell** aus. Wirft nicht bei Rückgabewert ≠ 0."""
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={"PATH": PATH, "LC_ALL": "C"},
    )


def missing_tools() -> list[str]:
    return [tool for tool in TOOLS if shutil.which(tool, path=PATH) is None]


# ── Erkennen ──────────────────────────────────────────────────────────────────


def _mounts_of(node: dict[str, Any]) -> list[str]:
    raw = node.get("mountpoints")
    if raw is None:
        raw = [node.get("mountpoint")]
    return [mount for mount in raw if mount]


def parse_lsblk(document: dict[str, Any]) -> list[Disk]:
    """Alle **USB-Datenträger** aus der JSON-Ausgabe von `lsblk -J`.

    Reine Funktion (getestet ohne Hardware, `scripts/usb_agent_check.py`). Ein Datenträger
    ist Kandidat, wenn er Typ `disk` hat und sein Transport `usb` ist. Alles andere —
    NVMe, SATA, Loop, Optisch — kommt hier gar nicht erst heraus.
    """
    disks: list[Disk] = []
    for node in document.get("blockdevices", []):
        if node.get("type") != "disk" or (node.get("tran") or "") != "usb":
            continue
        disk = Disk(
            path=str(node.get("path") or f"/dev/{node['name']}"),
            name=str(node["name"]),
            model=" ".join(str(node.get("model") or "").split()),
            serial=str(node.get("serial") or ""),
            size_bytes=int(node.get("size") or 0),
            transport="usb",
            mountpoints=_mounts_of(node),
        )
        for child in node.get("children") or []:
            disk.partitions.append(
                {
                    "path": str(child.get("path") or f"/dev/{child['name']}"),
                    "fstype": child.get("fstype") or "",
                    "label": child.get("label") or "",
                    "size_bytes": int(child.get("size") or 0),
                    "mountpoints": _mounts_of(child),
                }
            )
            disk.mountpoints.extend(_mounts_of(child))
        disks.append(disk)
    return disks


def _is_protected_mount(mountpoint: str) -> bool:
    if mountpoint == str(MOUNT):
        return False
    for protected in PROTECTED:
        if mountpoint == protected:
            return True
        if protected != "/" and mountpoint.startswith(protected.rstrip("/") + "/"):
            return True
    return False


def _may_be_unmounted_by_us(mountpoint: str) -> bool:
    return mountpoint == str(MOUNT) or mountpoint.startswith(REMOVABLE_MOUNT_PREFIXES)


def verdict(disk: Disk) -> tuple[bool, str | None]:
    """Darf dieser Datenträger formatiert werden? `(ja, Grund, wenn nein)`.

    **Die Sicherung vor dem Datenverlust.** Sie steht hier, in einer reinen Funktion, und
    nicht verstreut in den Aktionen: was formatiert werden darf, entscheidet genau eine
    Stelle, und der Test (`usb_agent_check.py`) hält sie fest.
    """
    if disk.size_bytes < 64 * 1024 * 1024:
        return False, "Datenträger ist kleiner als 64 MB."
    for mountpoint in disk.mountpoints:
        if _is_protected_mount(mountpoint):
            return False, f"Ein Teil dieses Datenträgers ist als {mountpoint} eingehängt."
        if not _may_be_unmounted_by_us(mountpoint):
            return False, (
                f"Ein Teil dieses Datenträgers ist unter {mountpoint} eingehängt — "
                "bitte dort zuerst aushängen."
            )
    return True, None


def ready_partition(disk: Disk) -> dict[str, Any] | None:
    """Die Partition, die AutoFlower eingerichtet hat (FAT32 mit der Kennung), falls da."""
    for partition in disk.partitions:
        if partition["fstype"] == "vfat" and partition["label"] == LABEL:
            return partition
    return None


def scan() -> list[Disk]:
    result = run(
        [
            "lsblk",
            "-J",
            "-b",
            "-o",
            "NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,MODEL,SERIAL,TRAN,MOUNTPOINTS",
        ]
    )
    if result.returncode != 0:
        # Ältere util-linux kennen MOUNTPOINTS nicht.
        result = run(
            ["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,MODEL,SERIAL,TRAN,MOUNTPOINT"]
        )
    if result.returncode != 0:
        raise RuntimeError(f"lsblk: {result.stderr.strip()}")
    return parse_lsblk(json.loads(result.stdout))


# ── Einhängen ─────────────────────────────────────────────────────────────────


def mounted_device() -> str | None:
    """Welches Gerät gerade unter `MOUNT` hängt (aus `/proc/mounts`), sonst `None`."""
    try:
        for line in Path("/proc/mounts").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == str(MOUNT):
                return parts[0]
    except OSError:
        pass
    return None


def mount(partition: str) -> str | None:
    """Hängt die Partition unter `MOUNT` ein. Gibt eine Fehlermeldung zurück oder `None`."""
    MOUNT.mkdir(parents=True, exist_ok=True)
    # FAT kennt keine Rechte: uid/gid/umask legen fest, wer schreiben darf. Der Container
    # läuft nicht als root, also `umask=000` — die Backups sind verschlüsselt oder liegen
    # ohnehin auf einem Stick, der in der Hand des Betreibers bleibt.
    result = run(
        [
            "mount",
            "-t",
            "vfat",
            "-o",
            "uid=0,gid=0,umask=000,noatime,flush,utf8",
            partition,
            str(MOUNT),
        ]
    )
    if result.returncode != 0:
        return result.stderr.strip() or "mount fehlgeschlagen"
    try:
        (MOUNT / BACKUP_FOLDER).mkdir(exist_ok=True)
    except OSError as error:
        return f"Ordner {BACKUP_FOLDER} nicht anlegbar: {error}"
    return None


def unmount() -> str | None:
    if mounted_device() is None:
        return None
    run(["sync"])
    result = run(["umount", str(MOUNT)])
    if result.returncode != 0:
        return result.stderr.strip() or "umount fehlgeschlagen"
    return None


# ── Einrichten (formatieren) ──────────────────────────────────────────────────


def partition_path(disk_path: str) -> str:
    """`/dev/sdb` → `/dev/sdb1`, `/dev/mmcblk0` → `/dev/mmcblk0p1`."""
    return f"{disk_path}p1" if disk_path[-1].isdigit() else f"{disk_path}1"


def format_disk(disk: Disk) -> str | None:
    """Schreibt den ganzen Datenträger neu: eine FAT32-Partition `MOTHERPLANT`.

    Gibt eine Fehlermeldung zurück oder `None`. **Vorher wird `verdict()` geprüft** — wer
    diese Funktion aufruft, ohne es getan zu haben, macht einen Fehler; `handle_request`
    ist die einzige Aufrufstelle.
    """
    allowed, reason = verdict(disk)
    if not allowed:
        return reason
    if mounted_device() is not None and mounted_device() in {p["path"] for p in disk.partitions}:
        error = unmount()
        if error:
            return f"Aushängen fehlgeschlagen: {error}"
    for partition in disk.partitions:
        for mountpoint in partition["mountpoints"]:
            if mountpoint != str(MOUNT):
                run(["umount", mountpoint])
    steps: list[tuple[str, list[str], str | None]] = [
        ("Signaturen löschen", ["wipefs", "-a", disk.path], None),
        (
            "Partitionstabelle schreiben",
            ["sfdisk", "--wipe", "always", disk.path],
            "label: dos\n,,c\n",  # eine Partition über den ganzen Platz, Typ c = FAT32 (LBA)
        ),
    ]
    for title, command, stdin in steps:
        result = subprocess.run(
            command,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env={"PATH": PATH, "LC_ALL": "C"},
        )
        if result.returncode != 0:
            return f"{title}: {(result.stderr or result.stdout).strip()}"
    run(["udevadm", "settle", "--timeout=20"])
    target = partition_path(disk.path)
    for _ in range(20):
        if Path(target).exists():
            break
        time.sleep(0.5)
    else:
        return f"Die neue Partition {target} ist nicht erschienen."
    result = run(["mkfs.vfat", "-F", "32", "-n", LABEL, target], timeout=600)
    if result.returncode != 0:
        return f"mkfs.vfat: {(result.stderr or result.stdout).strip()}"
    run(["udevadm", "settle", "--timeout=20"])
    return mount(target)


# ── Austausch mit dem Backend ─────────────────────────────────────────────────


def _write_json(path: Path, document: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    temporary.chmod(0o644)
    temporary.replace(path)


def build_state(disks: list[Disk], operation: dict[str, Any] | None) -> dict[str, Any]:
    """Der Stand, wie das Backend ihn liest. Reine Funktion aus Scan und Betriebszustand."""
    mounted = mounted_device()
    devices = []
    for disk in disks:
        allowed, reason = verdict(disk)
        partition = ready_partition(disk)
        is_mounted = mounted is not None and any(p["path"] == mounted for p in disk.partitions)
        entry: dict[str, Any] = {
            "path": disk.path,
            "model": disk.model,
            "serial": disk.serial,
            "size_bytes": disk.size_bytes,
            "prepared": partition is not None,
            "mounted": is_mounted,
            "formattable": allowed,
            "reason": reason,
            "contents": [
                {"fstype": p["fstype"], "label": p["label"], "size_bytes": p["size_bytes"]}
                for p in disk.partitions
            ],
        }
        if is_mounted:
            try:
                usage = shutil.disk_usage(MOUNT)
                entry["free_bytes"] = usage.free
                entry["total_bytes"] = usage.total
            except OSError:
                pass
        devices.append(entry)
    return {
        "updated_at": datetime.now(UTC).isoformat(),
        "label": LABEL,
        "folder": BACKUP_FOLDER,
        "missing_tools": missing_tools(),
        "devices": devices,
        "operation": operation,
    }


def handle_request(document: dict[str, Any], disks: list[Disk]) -> dict[str, Any]:
    """Führt eine Anforderung aus und gibt das Ergebnis zurück (`ok`, `message`)."""
    action = document.get("action")
    device = document.get("device")
    disk = next((item for item in disks if item.path == device), None)
    if action == "unmount":
        error = unmount()
        if error:
            return {"ok": False, "message": error}
        EJECTED.add(device or "")
        return {"ok": True, "message": "Der Stick kann jetzt abgezogen werden."}
    if disk is None:
        return {
            "ok": False,
            "message": f"{device} ist kein angeschlossener USB-Datenträger.",
        }
    if action == "format":
        missing = missing_tools()
        if missing:
            return {
                "ok": False,
                "message": (
                    f"Es fehlen Werkzeuge auf dem Host: {', '.join(missing)} "
                    "(Debian: `apt install dosfstools`)."
                ),
            }
        error = format_disk(disk)
        if error:
            return {"ok": False, "message": error}
        EJECTED.discard(device or "")
        return {"ok": True, "message": f"{disk.path} ist eingerichtet (FAT32, „{LABEL}“)."}
    if action == "mount":
        partition = ready_partition(disk)
        if partition is None:
            return {"ok": False, "message": "Dieser Datenträger ist nicht eingerichtet."}
        EJECTED.discard(device or "")
        error = mount(partition["path"])
        return {"ok": error is None, "message": error or "Eingehängt."}
    return {"ok": False, "message": f"Unbekannte Aktion: {action!r}."}


EJECTED: set[str] = set()
"""Datenträger, die der Benutzer ausgeworfen hat — sie werden nicht sofort wieder eingehängt."""


def auto_mount(disks: list[Disk]) -> None:
    """Hängt einen eingerichteten Stick ein, wenn noch keiner hängt; löst verwaiste Mounts."""
    current = mounted_device()
    known = {partition["path"] for disk in disks for partition in disk.partitions}
    if current is not None and current not in known:
        # Der Stick wurde gezogen, der Mount hängt noch (`umount -l` räumt ihn ab).
        run(["umount", "-l", str(MOUNT)])
        current = None
    if current is not None:
        return
    for disk in disks:
        partition = ready_partition(disk)
        if partition and disk.path not in EJECTED and not partition["mountpoints"]:
            mount(partition["path"])
            return


def process_requests(spool: Path, disks: list[Disk]) -> dict[str, Any] | None:
    """Arbeitet ältere Anforderungen ab; gibt die zuletzt bearbeitete Operation zurück."""
    requests = spool / "requests"
    results = spool / "results"
    last: dict[str, Any] | None = None
    for path in sorted(requests.glob("*.json")):
        request_id = path.stem
        if not REQUEST_ID.match(request_id):
            path.unlink(missing_ok=True)
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(document, dict):
                raise ValueError("kein Objekt")
        except (OSError, ValueError) as error:
            outcome = {"ok": False, "message": f"Anforderung unlesbar: {error}"}
            document = {}
        else:
            _write_json(
                spool / "state.json",
                build_state(disks, {"id": request_id, "running": True, "action": document.get("action")}),
            )
            try:
                outcome = handle_request(document, disks)
            except Exception as error:  # ein Fehler darf den Dienst nicht beenden
                outcome = {"ok": False, "message": f"Unerwarteter Fehler: {error}"}
        path.unlink(missing_ok=True)
        last = {
            "id": request_id,
            "running": False,
            "action": document.get("action"),
            "ok": outcome["ok"],
            "message": outcome["message"],
            "finished_at": datetime.now(UTC).isoformat(),
        }
        _write_json(results / f"{request_id}.json", last)
        disks = scan()
    return last


def prune_results(spool: Path, keep: int = 20) -> None:
    files = sorted((spool / "results").glob("*.json"), key=lambda item: item.stat().st_mtime)
    for path in files[:-keep]:
        path.unlink(missing_ok=True)


def once(spool: Path = SPOOL, last: dict[str, Any] | None = None) -> dict[str, Any] | None:
    (spool / "requests").mkdir(parents=True, exist_ok=True)
    (spool / "results").mkdir(parents=True, exist_ok=True)
    # Das Backend läuft nicht als root und schreibt hier Anforderungen hinein.
    (spool / "requests").chmod(0o777)
    disks = scan()
    handled = process_requests(spool, disks)
    if handled is not None:
        last = handled
        disks = scan()
    auto_mount(disks)
    disks = scan()
    _write_json(spool / "state.json", build_state(disks, last))
    prune_results(spool)
    return last


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "run"
    if os.geteuid() != 0:
        print("usb_agent.py muss als root laufen (mount, mkfs).", file=sys.stderr)
        return 1
    if mode == "once":
        once()
        return 0
    if mode != "run":
        print("Aufruf: usb_agent.py run|once", file=sys.stderr)
        return 2
    last: dict[str, Any] | None = None
    while True:
        try:
            last = once(SPOOL, last)
        except Exception as error:  # der Dienst bleibt am Leben
            print(f"usb_agent: {error}", file=sys.stderr, flush=True)
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
