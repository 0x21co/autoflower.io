#!/usr/bin/env python3
"""Prueft die Sicherungen von `scripts/usb_agent.py`, ohne Hardware und ohne root (WP-463b).

Was hier festgehalten wird, ist der Kern des Dienstes: **er formatiert nur USB-Sticks, nie
die Systemplatte.** Geprueft mit den JSON-Ausgaben, die `lsblk -J` liefert — einmal fuer den
NUC dieser Anlage (NVMe mit Windows-Partitionen, Debian, /home) und einmal fuer einen Stick.

Auf dem Host, wie die anderen `*_check.py`: braucht nur `python3`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("usb_agent", WURZEL / "scripts" / "usb_agent.py")
assert spec and spec.loader
agent = importlib.util.module_from_spec(spec)
sys.modules["usb_agent"] = agent  # dataclass(slots=True) schlaegt dort sein Modul nach
spec.loader.exec_module(agent)

befunde: list[str] = []


def pruefe(bedingung: bool, text: str) -> None:
    if not bedingung:
        befunde.append(text)


NUC = {
    "blockdevices": [
        {
            "name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "size": 512110190592,
            "tran": "nvme", "model": "Fanxiang S501Q", "mountpoints": [None],
            "children": [
                {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "type": "part", "size": 400,
                 "fstype": "ntfs", "mountpoints": [None]},
                {"name": "nvme0n1p6", "path": "/dev/nvme0n1p6", "type": "part", "size": 12,
                 "fstype": "ext4", "mountpoints": ["/"]},
                {"name": "nvme0n1p8", "path": "/dev/nvme0n1p8", "type": "part", "size": 80,
                 "fstype": "ext4", "mountpoints": ["/home"]},
            ],
        }
    ]
}


def stick(mountpoints: list[str | None], fstype: str | None = None, label: str | None = None):
    return {
        "blockdevices": [
            {
                "name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 15376000000,
                "tran": "usb", "model": "Ultra  Fit", "serial": "ABC", "mountpoints": [None],
                "children": [
                    {"name": "sdb1", "path": "/dev/sdb1", "type": "part", "size": 15000000000,
                     "fstype": fstype, "label": label, "mountpoints": mountpoints},
                ],
            }
        ]
    }


# 1. Die Systemplatte ist kein Kandidat — sie taucht gar nicht erst auf.
pruefe(agent.parse_lsblk(NUC) == [], "NVMe-Systemplatte darf kein Kandidat sein")

# 2. Ein leerer USB-Stick ist formatierbar, aber nicht eingerichtet.
disks = agent.parse_lsblk(stick([None]))
pruefe(len(disks) == 1, "USB-Stick nicht erkannt")
ok, grund = agent.verdict(disks[0])
pruefe(ok and grund is None, "leerer Stick muss formatierbar sein")
pruefe(agent.ready_partition(disks[0]) is None, "leerer Stick ist nicht eingerichtet")
pruefe(disks[0].model == "Ultra Fit", "Modellname nicht normalisiert")

# 3. Ein Stick mit der AutoFlower-Kennung ist eingerichtet.
eingerichtet = agent.parse_lsblk(stick([None], "vfat", agent.LABEL))[0]
pruefe(agent.ready_partition(eingerichtet) is not None, "eingerichteter Stick nicht erkannt")
fremd = agent.parse_lsblk(stick([None], "vfat", "PHOTOS"))[0]
pruefe(agent.ready_partition(fremd) is None, "fremder FAT-Stick darf nicht als eingerichtet gelten")

# 4. Ein USB-Datentraeger mit Systempartition wird NIE formatiert.
for punkt in ("/", "/home", "/boot", "/boot/efi", "/var", "/usr", "/var/lib/docker", "[SWAP]"):
    d = agent.parse_lsblk(stick([punkt], "ext4"))[0]
    erlaubt, _ = agent.verdict(d)
    pruefe(not erlaubt, f"USB-Datentraeger mit {punkt} darf nicht formatiert werden")

# 5. Den eigenen Mount und Desktop-Automounts loest der Dienst selbst; alles andere nicht.
pruefe(agent.verdict(agent.parse_lsblk(stick([str(agent.MOUNT)], "vfat", agent.LABEL))[0])[0],
       "eigener Mount muss formatierbar bleiben")
pruefe(agent.verdict(agent.parse_lsblk(stick(["/media/thomas/STICK"], "vfat"))[0])[0],
       "Desktop-Automount muss formatierbar sein (wird ausgehaengt)")
pruefe(not agent.verdict(agent.parse_lsblk(stick(["/srv/daten"], "ext4"))[0])[0],
       "fremder Einhaengepunkt darf nicht stillschweigend ausgehaengt werden")

# 6. Zu kleine Datentraeger, Partitionsnamen, Anforderungs-Kennungen.
klein = stick([None])
klein["blockdevices"][0]["size"] = 1024
pruefe(not agent.verdict(agent.parse_lsblk(klein)[0])[0], "winziger Datentraeger muss abgelehnt werden")
pruefe(agent.partition_path("/dev/sdb") == "/dev/sdb1", "Partitionsname sdb")
pruefe(agent.partition_path("/dev/mmcblk0") == "/dev/mmcblk0p1", "Partitionsname mmcblk")
for gut in ("a" * 32, "0123456789abcdef" * 2):
    pruefe(bool(agent.REQUEST_ID.match(gut)), f"Kennung {gut} muss gueltig sein")
for schlecht in ("../../etc/passwd", "a" * 31, "A" * 32, "a" * 32 + "x"):
    pruefe(not agent.REQUEST_ID.match(schlecht), f"Kennung {schlecht!r} muss ungueltig sein")

# 7. Eine Anforderung fuer ein nicht angeschlossenes Geraet (z. B. die Systemplatte) scheitert.
antwort = agent.handle_request({"action": "format", "device": "/dev/nvme0n1"}, [])
pruefe(antwort["ok"] is False, "Format der Systemplatte muss abgelehnt werden")
antwort = agent.handle_request({"action": "format", "device": "/dev/nvme0n1"}, disks)
pruefe(antwort["ok"] is False, "Format eines nicht gelisteten Geraets muss abgelehnt werden")

if befunde:
    print(f"usb_agent_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
    for befund in befunde:
        print(f"  - {befund}", file=sys.stderr)
    sys.exit(1)
print("usb_agent_check: Sicherungen des USB-Dienstes halten.")
