#!/usr/bin/env python3
"""Ein speicherndes Formular klappt nach dem Speichern zu (WP-119, WP-205).

**Der Anlass ist ein Rückfall.** WP-119 hat das Verhalten als Muster gebaut: `<Karte>`
stellt über `KlappeContext` eine Klappe bereit, `useSubmit` schliesst sie. Der Kommentar
dort sagt, warum es ein Kontext ist und kein Argument: „eine Klappe, die man vergessen
kann, wird vergessen."

**Vergessen wurde sie trotzdem — an vier Stellen auf einmal.** Die Anlegen-Formulare aus
WP-075 benutzten ein natives `<details className="adder">`. Das ist ein **zweiter**
Klappmechanismus mit einem anderen Vertrag, und `useSubmit` kannte ihn nicht. Wer eine Zone
anlegte, sah das Formular danach offen stehen und klickte ein zweites Mal — genau die
Beschwerde, die WP-119 schon einmal behoben hatte.

Diese Prüfung findet den Rückfall. Sie prüft **zwei** Dinge:

1. **Kein rohes `<details className="adder">`.** Dafür gibt es `<Anlegen>`; es stellt
   dieselbe Klappe bereit wie `<Karte>`.
2. **Kein `useSubmit(…, …, null)` ohne Begründung daneben.** `null` schaltet das Zuklappen
   ausdrücklich ab — das ist für „Ausprobieren"-Aktionen richtig (ein Probebild will man
   sehen, nicht wegklicken) und für einen Editor falsch. Wer es benutzt, schreibt einen
   Kommentar in die Zeilen davor.

**Was diese Prüfung nicht kann:** sie sieht nicht, ob ein `useSubmit` überhaupt in einer
Klappe sitzt — dafür müsste sie den JSX-Baum verstehen. Ein Formular ohne jede Klappe ist
in Ordnung, wenn es das ganze Karteninnere ist; es ist ein Fehler, wenn eine Liste
darüber steht. Diese Unterscheidung bleibt Handarbeit. Was hier steht, sind die beiden
Muster, die **maschinell** entscheidbar sind.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1] / "frontend"
BEREICHE = ("app", "components")

ROHES_DETAILS = re.compile(r'<details[^>]*className="adder"')
NULL_KLAPPE = re.compile(r"^\s*null,\s*$")


def dateien() -> list[Path]:
    gefunden: list[Path] = []
    for bereich in BEREICHE:
        gefunden.extend(sorted((WURZEL / bereich).rglob("*.tsx")))
    return [d for d in gefunden if "node_modules" not in d.parts]


def main() -> int:
    befunde: list[str] = []

    for datei in dateien():
        text = datei.read_text(encoding="utf-8")
        zeilen = text.split("\n")
        rel = datei.relative_to(WURZEL.parent)

        for nummer, zeile in enumerate(zeilen, start=1):
            if ROHES_DETAILS.search(zeile) and datei.name != "Form.tsx":
                befunde.append(
                    f"{rel}:{nummer} — rohes <details className=\"adder\">.\n"
                    f"    Dafuer gibt es <Anlegen titel=\"...\">: es stellt dieselbe Klappe\n"
                    f"    bereit wie <Karte>, und useSubmit schliesst sie nach dem Speichern.\n"
                    f"    Ohne das bleibt das Formular offen stehen (WP-205)."
                )

        # `useSubmit(...)` mit ausdruecklichem `null` als drittem Argument. Gesucht wird
        # die `null,`-Zeile innerhalb der naechsten zehn Zeilen nach einem `useSubmit(` —
        # das ist gropp genug fuer jede Schreibweise, die Prettier erzeugt, und eng genug,
        # um nicht ein `null` aus einem anderen Aufruf zu erwischen.
        for nummer, zeile in enumerate(zeilen, start=1):
            if "useSubmit(" not in zeile:
                continue
            fenster = zeilen[nummer : nummer + 10]
            for versatz, kandidat in enumerate(fenster):
                if not NULL_KLAPPE.match(kandidat):
                    continue
                # Eine Begruendung in den drei Zeilen davor genuegt.
                davor = fenster[max(0, versatz - 3) : versatz]
                if any("//" in z or "*" in z for z in davor):
                    break
                befunde.append(
                    f"{rel}:{nummer + versatz + 1} — useSubmit(..., ..., null) ohne Begruendung.\n"
                    f"    `null` schaltet das Zuklappen ab. Fuer eine Ausprobier-Aktion ist das\n"
                    f"    richtig (ein Probebild will man sehen); fuer einen Editor nicht.\n"
                    f"    Wenn es Absicht ist: einen Kommentar in die Zeilen davor (WP-205)."
                )
                break

    if befunde:
        print(f"form_klappe_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(f"form_klappe_check: {len(dateien())} Dateien, kein Rueckfall.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
