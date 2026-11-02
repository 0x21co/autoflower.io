#!/usr/bin/env python3
"""Was in der `.env` steht, muss auch im Container ankommen (WP-185).

**Der Anlass ist ein Fehler, den kein bestehender Test sehen konnte.** Am 2026-09-06 lief
eine Kundeninstanz mit `MOTHERPLANT_PUBLIC_INSTANCE=true` in ihrer `.env`, und `/health`
meldete `public_instance: false`. Der Grund liegt nicht im Python: `docker-compose.yml`
zaehlt die Umgebung des Backends **einzeln** auf, und was dort nicht steht, erreicht den
Container nie.

Der Riegel aus WP-183a sah damit konfiguriert aus und war wirkungslos — **schlimmer als
keiner**, denn er sieht aus wie einer. Dieselbe Sorte wie das `saved: true` ohne Deckung
aus WP-177.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(`docs/STATUS.md`); ein Test im Container sieht `docker-compose.yml` gar nicht. Ein Test,
der die Datei nicht findet und sich selbst ueberspringt, waere schlimmer als keiner — er
stuende gruen in der Liste. Also auf dem Host, wie `i18n_check.py`.

**Warum die Namen nicht hier stehen.** Sie stehen in `PUBLIC_INSTANCE_REQUIREMENTS` in
`backend/core/config.py` und werden hier aus dem Quelltext gelesen (`ast`, kein Import —
das spart pydantic auf dem Host). Zwei Listen waeren eine zu viel: die zweite ist die, die
man beim Ergaenzen vergisst, und genau das ist der Fehler, den diese Datei verhindern soll.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
COMPOSE = WURZEL / "docker" / "docker-compose.yml"
BEISPIEL = WURZEL / ".env.example"
CONFIG = WURZEL / "backend" / "core" / "config.py"

ZUSAETZLICH: tuple[str, ...] = (
    # Der Schalter selbst. Er steht nicht in `PUBLIC_INSTANCE_REQUIREMENTS`, weil er nicht
    # *verlangt wird*, sondern *verlangt* — ankommen muss er trotzdem, sonst prueft
    # niemand etwas. Das war der Fehler vom 2026-09-06.
    "MOTHERPLANT_PUBLIC_INSTANCE",
    # Die Mengenbegrenzung am Ingest (WP-183b). Eine Grenze, die den Container nicht
    # erreicht, ist keine.
    "MOTHERPLANT_INGEST_MAX_PER_MINUTE",
    # Die Mengenbegrenzung am Bildpfad (WP-216). Dasselbe Argument, zweiter Zaehler.
    "MOTHERPLANT_INGEST_MAX_IMAGES_PER_MINUTE",
    # Der Leerlauf-Ablauf der Sitzung (WP-202). Dasselbe Argument: eine Frist, die den
    # Container nicht erreicht, ist keine — und man sieht es nirgends.
    "MOTHERPLANT_SESSION_IDLE_DAYS",
)


def aus_der_konfiguration() -> tuple[str, ...]:
    """Die Namen aus `PUBLIC_INSTANCE_REQUIREMENTS`, aus dem Quelltext gelesen."""
    baum = ast.parse(CONFIG.read_text(encoding="utf-8"))
    for knoten in baum.body:
        ziele = (
            [knoten.target]
            if isinstance(knoten, ast.AnnAssign)
            else knoten.targets
            if isinstance(knoten, ast.Assign)
            else []
        )
        namen = [z.id for z in ziele if isinstance(z, ast.Name)]
        if "PUBLIC_INSTANCE_REQUIREMENTS" not in namen or knoten.value is None:
            continue
        if not isinstance(knoten.value, ast.Tuple):
            break
        gefunden = []
        for eintrag in knoten.value.elts:
            if isinstance(eintrag, ast.Tuple) and isinstance(eintrag.elts[0], ast.Constant):
                gefunden.append(str(eintrag.elts[0].value))
        if gefunden:
            return tuple(gefunden)
    print(
        "compose_env_check: PUBLIC_INSTANCE_REQUIREMENTS nicht in "
        f"{CONFIG.relative_to(WURZEL)} gefunden. Wurde die Liste umbenannt?",
        file=sys.stderr,
    )
    raise SystemExit(1)


def main() -> int:
    namen = (*aus_der_konfiguration(), *ZUSAETZLICH)
    compose = COMPOSE.read_text(encoding="utf-8")
    beispiel = BEISPIEL.read_text(encoding="utf-8")
    befunde: list[str] = []

    for name in namen:
        # **Absichtlich kein YAML-Parser.** Compose-Dateien tragen Anker und Verweise; ein
        # Parser, der sie aufloest, prueft etwas anderes als das, was ein Mensch beim
        # Nachlesen sieht.
        if not re.search(rf"^\s*{re.escape(name)}:\s*\$\{{{re.escape(name)}", compose, re.M):
            befunde.append(
                f"{name} wird von docker/docker-compose.yml nicht an den Container "
                f"weitergereicht. Es fehlt eine Zeile im `environment:` des Backends:\n"
                f"      {name}: ${{{name}:-...}}\n"
                f"    Ohne sie laeuft die Anlage mit dem Vorgabewert weiter — ohne Fehler "
                f"und ohne Hinweis."
            )
        if not re.search(rf"^{re.escape(name)}=", beispiel, re.M):
            befunde.append(
                f"{name} steht nicht in .env.example. Ein Schalter, den nur findet, wer "
                f"die Compose-Datei liest, ist keiner — die liest niemand, der eine "
                f"Anlage einrichtet."
            )

    if befunde:
        print(f"compose_env_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(f"compose_env_check: {len(namen)} Einstellungen kommen im Container an.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
