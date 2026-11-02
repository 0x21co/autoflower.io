#!/usr/bin/env python3
"""Kann der Backend-Container sich als Nicht-root noch selbst Geraeteknoten anlegen? (WP-275)

**Der Anlass:** `drivers/esp32_serial.py::_ensure_node()` und
`motherplant_camera.discovery.ensure_node()` legen `/dev/ttyACM0`/`/dev/ttyUSB0`/
`/dev/videoN` per `os.mknod()` an, wenn sie im Container fehlen. Das verlangt
`CAP_MKNOD` — eine Faehigkeit, die ein Nicht-root-Prozess in Docker grundsaetzlich
nicht hat, unabhaengig von Gruppenmitgliedschaft (`dialout`/`video`) und den
`device_cgroup_rules` in `docker-compose.yml` (die nur regeln, **welche**
Major-Nummern erlaubt sind, nicht **ob** der Prozess ueberhaupt mknod darf). Am
2026-09-11 an echter Hardware reproduziert: `PermissionError: [Errno 13]` beim
allerersten Zugriff auf ein frisch geflashtes Board bzw. eine USB-Kamera.

**Fix:** `docker/Dockerfile.backend` setzt `cap_mknod+ep` per `setcap` auf den
Python-Interpreter im `prod`-Ziel, vor `USER motherplant`. Dieser Check stellt
sicher, dass die Zeile (und das dafuer noetige Paket `libcap2-bin`) nicht
versehentlich verschwindet, z. B. bei einem Refactoring des Dockerfiles.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(docs/STATUS.md); das Dockerfile selbst erreicht keinen Testlauf im Container.
Also auf dem Host, wie `proxy_conf_check.py`/`nginx_hub_conf_check.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
DOCKERFILE = WURZEL / "docker" / "Dockerfile.backend"


def pruefe(dockerfile: Path) -> list[str]:
    if not dockerfile.is_file():
        return [f"{dockerfile.relative_to(WURZEL)} fehlt."]

    text = dockerfile.read_text(encoding="utf-8")
    befunde: list[str] = []

    if "libcap2-bin" not in text:
        befunde.append(
            f"{dockerfile.name}: 'libcap2-bin' fehlt in der apt-get-Installation — "
            "ohne das Paket gibt es kein 'setcap' im Image."
        )

    prod_match = re.search(r"^FROM base AS prod\b(.*?)(?=^FROM |\Z)", text, re.MULTILINE | re.DOTALL)
    if prod_match is None:
        befunde.append(f"{dockerfile.name}: 'FROM base AS prod'-Stufe nicht gefunden.")
        return befunde

    prod_stufe = prod_match.group(1)

    setcap_treffer = re.search(r"^RUN\s+setcap\s+cap_mknod\+ep\b", prod_stufe, re.MULTILINE)
    if setcap_treffer is None:
        befunde.append(
            f"{dockerfile.name}: kein 'setcap cap_mknod+ep' in der prod-Stufe gefunden — "
            "ohne CAP_MKNOD scheitert os.mknod() fuer Nodes/Kameras mit "
            "PermissionError (WP-275)."
        )
        return befunde

    user_treffer = re.search(r"^USER\s+motherplant\b", prod_stufe, re.MULTILINE)
    if user_treffer is not None and setcap_treffer.start() > user_treffer.start():
        befunde.append(
            f"{dockerfile.name}: 'setcap' steht nach 'USER motherplant' — Dateicapabilities "
            "muessen als root gesetzt werden, also vor dem User-Wechsel."
        )

    return befunde


def main() -> int:
    befunde = pruefe(DOCKERFILE)

    if befunde:
        print(f"dockerfile_mknod_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(
        "dockerfile_mknod_check: setcap cap_mknod+ep steht vor USER motherplant, "
        "libcap2-bin ist installiert."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
