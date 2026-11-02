#!/usr/bin/env python3
"""Liest `instance.sh firmware` den Katalog mit der DB-Container-Identitaet? (WP-388)

Die Instanz-`.env` wird an Docker Compose uebergeben, aber nicht in die Host-Shell
exportiert. Ein Host-Fallback fuer `POSTGRES_USER`/`POSTGRES_DB` kann deshalb von einer
bestehenden Datenbank abweichen. Der Check haelt fest, dass psql beide Werte erst im
DB-Container expandiert und der alte `motherplant`-Fallback nicht zurueckkehrt.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
SKRIPT = WURZEL / "scripts" / "instance.sh"


def pruefe(skript: Path) -> list[str]:
    text = skript.read_text(encoding="utf-8")
    befunde: list[str] = []
    treffer = re.search(
        r"^befehl_firmware\(\)\s*\{(.*?)^\}", text, re.MULTILINE | re.DOTALL
    )
    if treffer is None:
        return ["instance.sh: Funktion 'befehl_firmware' fehlt."]

    funktion = treffer.group(1)
    if 'exec -T db sh -c' not in funktion:
        befunde.append(
            "instance.sh: der Katalogabruf laeuft nicht ueber die Shell des "
            "DB-Containers; dessen POSTGRES_USER/POSTGRES_DB bleiben damit unsichtbar."
        )
    for variable in ("POSTGRES_USER", "POSTGRES_DB"):
        if f'${variable}' not in funktion:
            befunde.append(
                f"instance.sh: der Katalogabruf verwendet ${variable} aus dem "
                "DB-Container nicht."
            )
    if re.search(r'POSTGRES_(?:USER|DB):-motherplant', funktion):
        befunde.append(
            "instance.sh: der falsche Host-Fallback 'motherplant' ist im "
            "Katalogabruf wieder vorhanden."
        )

    return befunde


def main() -> int:
    befunde = pruefe(SKRIPT)
    if befunde:
        print(f"instance_firmware_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1
    print(
        "instance_firmware_check: Firmware-Katalog nutzt POSTGRES_USER und "
        "POSTGRES_DB aus dem DB-Container."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
