#!/usr/bin/env python3
"""Zeigt `GNUPGHOME` weiterhin auf das persistente Backup-Volume?

**Der Anlass:** `gpg --import` (docs/DEVELOPMENT.md, "Backup verschlüsseln") legt seinen
Schlüsselbund ohne eine explizite `GNUPGHOME` unter `/home/motherplant/.gnupg` an — und das
ist **kein Volume**. `docker-compose.prod.yml` hängt für `backend` nur `/certs`,
`/backups`, `/data/media` und `/mosquitto/auth` ein. Jedes `instance.sh aktualisieren`
erzeugt den Container neu; ohne `GNUPGHOME` unter einem der eingehängten Pfade nimmt das
den importierten Schlüssel mit — Backups brechen beim nächsten Lauf mit "No public key",
ohne dass irgendjemand `docker-compose.yml` geändert hätte.

**Warum das kein pytest ist.** `docker compose run` hängt nur `backend/` ein
(docs/STATUS.md); ein Test im Container sähe `docker/docker-compose.yml` gar nicht — er
würde sich selbst überspringen und grün dastehen. Also auf dem Host, wie
`compose_env_check.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
COMPOSE = WURZEL / "docker" / "docker-compose.yml"

# Volumes, die `backend` sowohl in der Basis- als auch der Prod-Datei tatsächlich
# eingehängt bekommt (siehe docker-compose.prod.yml, `volumes: !override`).
PERSISTENTE_PFADE: tuple[str, ...] = ("/backups", "/data/media", "/certs", "/mosquitto/auth")


def main() -> int:
    text = COMPOSE.read_text(encoding="utf-8")
    treffer = re.search(r"^\s*GNUPGHOME:\s*(\S+)\s*$", text, re.M)
    if treffer is None:
        print(
            f"gnupg_home_check: GNUPGHOME steht nicht (mehr) in "
            f"{COMPOSE.relative_to(WURZEL)}. Ohne die Zeile legt gpg seinen Schluesselbund "
            f"im Containerheim an — der ist kein Volume und verschwindet beim naechsten "
            f"'instance.sh aktualisieren'.",
            file=sys.stderr,
        )
        return 1

    wert = treffer.group(1)
    if not any(wert.startswith(pfad) for pfad in PERSISTENTE_PFADE):
        print(
            f"gnupg_home_check: GNUPGHOME steht auf '{wert}' — das liegt unter keinem der "
            f"fuer 'backend' tatsaechlich eingehaengten Volumes ({', '.join(PERSISTENTE_PFADE)}). "
            f"Ein importierter GPG-Schluessel wuerde beim naechsten Deploy verschwinden.",
            file=sys.stderr,
        )
        return 1

    print(f"gnupg_home_check: GNUPGHOME ('{wert}') liegt unter einem persistenten Volume.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
