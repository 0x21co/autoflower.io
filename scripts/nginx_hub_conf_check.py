#!/usr/bin/env python3
"""Loest der lokale TLS-Proxy seinen Upstream weiterhin nur einmal beim Start auf? (WP-278)

**Der Anlass:** `docker/nginx/nginx.conf.template` (lokale Standardweg-Anlage, WP-124)
verwendete `proxy_pass http://frontend:3000;` mit einem festen Namen. nginx loest einen
solchen Namen einmal beim eigenen Start auf und haelt die IP danach fest — bekommt der
Frontend-Container spaeter eine neue IP (Update, Restore, Host-Neustart mit anderer
Anlegereihenfolge), zeigt der Proxy auf eine verwaiste Adresse und liefert 502, bis ihn
jemand von Hand neu startet. Zweimal in derselben Nacht (2026-09-11/12) am Intel-NUC-Hub
aufgetreten.

Der Fix (Docker-eigener Resolver plus Upstream als **Variable**, dasselbe bereits
bewaehrte Muster wie im Kantenproxy fuer Cloud-Instanzen, `docker/proxy/nginx.conf`)
verschiebt die Aufloesung auf den Zeitpunkt jeder Anfrage. Dieser Check stellt sicher,
dass niemand versehentlich wieder auf einen festen Namen zurueckfaellt.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(docs/STATUS.md); ein Test im Container saehe die Vorlage unter `docker/nginx/` gar
nicht. Also auf dem Host, wie `proxy_conf_check.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
VORLAGE = WURZEL / "docker" / "nginx" / "nginx.conf.template"


def pruefe(vorlage: Path) -> list[str]:
    if not vorlage.is_file():
        return [f"{vorlage.relative_to(WURZEL)} fehlt."]

    text = vorlage.read_text(encoding="utf-8")
    befunde: list[str] = []

    if not re.search(r"^\s*resolver\s+127\.0\.0\.11\b", text, re.MULTILINE):
        befunde.append(
            f"{vorlage.name}: kein 'resolver 127.0.0.11 ...' im http-Block — ohne "
            "Docker-Resolver loest nginx den Upstream nur einmal beim Start auf."
        )

    if re.search(r"proxy_pass\s+http://frontend:3000\s*;", text):
        befunde.append(
            f"{vorlage.name}: 'proxy_pass http://frontend:3000;' mit festem Namen "
            "gefunden — das ist genau der WP-278-Fehler (verwaiste IP nach "
            "Container-Neuerstellung)."
        )

    if not re.search(r"set\s+\$upstream\s+frontend\s*;\s*\n\s*proxy_pass\s+http://\$upstream:3000\s*;", text):
        befunde.append(
            f"{vorlage.name}: kein Variablen-Upstream ('set $upstream frontend;' + "
            "'proxy_pass http://$upstream:3000;') fuer das Frontend gefunden."
        )

    return befunde


def main() -> int:
    befunde = pruefe(VORLAGE)

    if befunde:
        print(f"nginx_hub_conf_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(
        "nginx_hub_conf_check: Frontend-Upstream loest laufzeitseitig auf (Resolver + "
        "Variable), kein fester Name."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
