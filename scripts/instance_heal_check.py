#!/usr/bin/env python3
"""Bringt `instance.sh heilen` nach einem Neustart auch die Kundeninstanzen selbst
wieder hoch, nicht nur den Kantenproxy? (WP-280)

**Der Anlass:** Jede Kundeninstanz (`instanzen/<name>/`) ist ein eigenes
Compose-Projekt auf derselben `docker/docker-compose.yml`-Basis wie der lokale Hub
(`compose_fuer()`), inklusive `restart: unless-stopped` je Container — und genau das
prueft, wie beim Hub (WP-277), keine `depends_on`/Health-Reihenfolge. Vor WP-280 kannte
`instance.sh heilen` nur das Netzproblem des Kantenproxys (kein `networks:` in
`docker/proxy/docker-compose.yml`); eine Instanz, die nach einem Host-Neustart auf
„Exited" haengenblieb, kam dabei nicht wieder hoch.

Dieser Check stellt sicher, dass `heilen_instanzen()`
1. existiert und aus `befehl_heilen()` aufgerufen wird,
2. `compose_fuer` mit `up -d --wait` aufruft (kein blosses `up -d`, das WP-277s
   Health-Reihenfolge-Problem nicht loest),
3. das in einem `if`/`else` tut, nicht als blanke Anweisung — unter `set -euo
   pipefail` (Kopf der Datei) wuerde eine fehlgeschlagene Instanz sonst die ganze
   Schleife abbrechen, statt nur sich selbst zu melden.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(docs/STATUS.md); ein Test im Container saehe `scripts/instance.sh` gar nicht. Auf dem
Host, wie `systemd_unit_check.py` — reine Textpruefung, kein echtes Docker noetig
(das gibt es in dieser Entwicklungsumgebung ohnehin nicht).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
SKRIPT = WURZEL / "scripts" / "instance.sh"


def pruefe(skript: Path) -> list[str]:
    if not skript.is_file():
        return [f"{skript.relative_to(WURZEL)} fehlt."]

    text = skript.read_text(encoding="utf-8")
    befunde: list[str] = []

    funktion_treffer = re.search(r"^heilen_instanzen\(\)\s*\{(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    if funktion_treffer is None:
        befunde.append(
            f"{skript.name}: Funktion 'heilen_instanzen' fehlt — ohne sie startet "
            "'heilen' nur den Kantenproxy neu, nicht die Kundeninstanzen (WP-280)."
        )
        return befunde
    funktion = funktion_treffer.group(1)

    if not re.search(r"compose_fuer[^\n]*up -d --wait\b", funktion):
        befunde.append(
            f"{skript.name}: 'heilen_instanzen' ruft compose_fuer nicht mit "
            "'up -d --wait' auf — ohne --wait meldet der Aufruf 'gestartet', bevor "
            "die Healthchecks liefen (derselbe Fehler wie vor WP-277 beim Hub)."
        )

    if not re.search(r"if\s+\$\(compose_fuer.*?up -d --wait", funktion, re.DOTALL):
        befunde.append(
            f"{skript.name}: der compose-Aufruf in 'heilen_instanzen' steht nicht in "
            "einem if/else — unter 'set -euo pipefail' wuerde eine fehlgeschlagene "
            "Instanz sonst die ganze Schleife ueber alle Instanzen abbrechen."
        )

    befehl_heilen_treffer = re.search(r"^befehl_heilen\(\)\s*\{(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    if befehl_heilen_treffer is None:
        befunde.append(f"{skript.name}: Funktion 'befehl_heilen' fehlt.")
    elif "heilen_instanzen" not in befehl_heilen_treffer.group(1):
        befunde.append(
            f"{skript.name}: 'befehl_heilen' ruft 'heilen_instanzen' nicht auf — "
            "der Boot-Weg (WP-279, motherplant-edge-heal.service) riefe damit "
            "weiterhin nur den Netzproblem-Teil auf, nicht den Instanz-Neustart."
        )

    return befunde


def main() -> int:
    befunde = pruefe(SKRIPT)

    if befunde:
        print(f"instance_heal_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(
        "instance_heal_check: 'heilen' startet Kundeninstanzen einzeln mit "
        "'up -d --wait' neu, bevor der Kantenproxy angefasst wird — ein Fehlschlag "
        "je Instanz bricht die Schleife nicht ab."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
