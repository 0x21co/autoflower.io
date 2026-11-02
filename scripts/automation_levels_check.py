#!/usr/bin/env python3
"""Prueft die Stufentabelle in der Doku gegen die gemeinsame Matrix (WP-378).

Die Matrix liegt in `backend/tests/fixtures/automation_levels.json`; Backend-Test und
Frontend-Test pruefen Laufzeitcode und Oberflaeche dagegen. Dieses Skript deckt die Doku
ab, die im Container nicht erreichbar ist (siehe check.sh).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
MATRIX = WURZEL / "backend/tests/fixtures/automation_levels.json"
DOKU = WURZEL / "docs/ANALYSE_UND_DATENLEBENSZYKLUS.md"


def ja(wert: bool) -> str:
    return "Ja" if wert else "Nein"


def main() -> int:
    matrix = json.loads(MATRIX.read_text())["levels"]
    zeilen = {}
    for zeile in DOKU.read_text().splitlines():
        zellen = [z.strip() for z in zeile.strip().strip("|").split("|")]
        if len(zellen) == 5 and zellen[0] in {"0", "1", "2", "3–5"}:
            zeilen[zellen[0]] = zellen[1:]
    fehler = []
    for row in matrix:
        schluessel = str(row["level"]) if row["level"] < 3 else "3–5"
        erwartet = ["Ja", "Ja", ja(row["new_recommendations"]), ja(row["rules_act"])]
        if zeilen.get(schluessel) != erwartet:
            fehler.append(f"Stufe {row['level']}: Doku {zeilen.get(schluessel)}, Matrix {erwartet}")
    for fehl in fehler:
        print("automation_levels_check:", fehl)
    if not fehler:
        print("automation_levels_check: Stufentabelle der Doku stimmt mit der Matrix ueberein.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
