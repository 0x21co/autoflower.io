#!/usr/bin/env python3
"""Warten `install.sh`/`update.sh` auf das Backend an der Adresse, die es tatsaechlich
published, oder fest auf `127.0.0.1`? (WP-287)

**Der Anlass:** `docker-compose.yml` published den Backend-Port unter
`${BIND_ADDRESS:-127.0.0.1}:${BACKEND_PORT:-8000}:8000` (WP-124) — `BIND_ADDRESS` ist
eine bewusst unterstuetzte Einstellung (LAN-IP, `0.0.0.0`, ...), kein interner
Implementierungsdetail. Beide Skripte curlten den Warte-Health-Check bislang hart gegen
`127.0.0.1`. Auf einer Anlage mit `BIND_ADDRESS=192.168.x.x` lauscht das Backend dort
gar nicht — der Check meldete nach 60/90 Sekunden garantiert "Backend antwortet nicht",
obwohl es laengst lief. Am 2026-09-12 an einem echten Hub aufgetreten, samt eines
gestarteten (aber falschen) Rollback-Vorschlags.

**Warum das kein pytest ist.** Reines Bash, keine Anwendungslogik im Container —
dieselbe Begruendung wie bei `systemd_unit_check.py`/`nginx_hub_conf_check.py`. Auf dem
Host, braucht nur `bash`/Textpruefung.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
UPDATE = WURZEL / "scripts" / "update.sh"
INSTALL = WURZEL / "scripts" / "install.sh"

# Ein fest verdrahtetes 127.0.0.1 in einem curl-Aufruf gegen /health ist genau der
# WP-287-Fehler — unabhaengig davon, ob der Port dynamisch ist.
FESTER_HEALTHCHECK = re.compile(r'curl\s+-fsS\s+"http://127\.0\.0\.1:[^"]*?/health"')

# Beide Skripte muessen BIND_ADDRESS aus der .env lesen, bevor sie den Health-Check
# bauen — sonst bleibt nur der Zufall, dass BIND_ADDRESS zufaellig 127.0.0.1 ist.
LIEST_BIND_ADDRESS = re.compile(r"grep\s+-E\s+'\^BIND_ADDRESS='\s+\.env")


def pruefe(datei: Path) -> list[str]:
    if not datei.is_file():
        return [f"{datei.relative_to(WURZEL)} fehlt."]

    text = datei.read_text(encoding="utf-8")
    befunde: list[str] = []

    fund = FESTER_HEALTHCHECK.search(text)
    if fund:
        zeile = text.count("\n", 0, fund.start()) + 1
        befunde.append(
            f"{datei.name}:{zeile}: fester 'curl ... http://127.0.0.1:.../health' "
            "gefunden — das ignoriert BIND_ADDRESS aus der .env (WP-287)."
        )

    if not LIEST_BIND_ADDRESS.search(text):
        befunde.append(
            f"{datei.name}: liest BIND_ADDRESS nicht aus der .env — der Health-Check "
            "kann dann nur zufaellig zur tatsaechlichen Bind-Adresse passen."
        )

    return befunde


def main() -> int:
    befunde = [*pruefe(UPDATE), *pruefe(INSTALL)]
    if befunde:
        print("bind_address_healthcheck_check: Funde:")
        for befund in befunde:
            print(f"  - {befund}")
        return 1

    print("bind_address_healthcheck_check: beide Skripte lesen BIND_ADDRESS, kein fester "
          "127.0.0.1-Health-Check gefunden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
