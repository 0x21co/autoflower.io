# ADR-0034 — Fähigkeitskatalog statt fester Sechs-Werkzeuge-Liste für KI-Werkzeuge

**Datum:** 2026-09-17 · **Status:** akzeptiert, konkrete Umsetzung entfernt (WP-501,
2026-09-27) · **Spec:** §33, §34, §54–56, §77
· **WP:** 397, 400 · **Entschieden vom Benutzer am 2026-09-17**

> **Nachtrag WP-501 (2026-09-27):** Der Grow Coach — die einzige Umsetzung dieses
> Fähigkeitskatalogs — ist auf ausdrücklichen Benutzerauftrag vollständig entfernt worden,
> inklusive der gesamten KI-Anbieterschicht (kein anderes Feature rief ein Sprachmodell
> auf). Diese Entscheidung bleibt als Architekturvorgabe für eine künftige KI-Fläche
> gültig, beschreibt aber aktuell keinen laufenden Code mehr.

## Kontext

WP-397 hat mit `docs/product/GROW_COACH_KONZEPT.md` ein verbindliches Zielbild für
den heutigen Insights-Bereich festgelegt: den **Grow Coach**. Seine Kernanforderung
aus §4 lautet, dass freie Nutzerfragen niemals auf eine feste Liste vorbereiteter
Fragen oder Intents begrenzt sein dürfen. Stattdessen soll das Sprachmodell
**Fähigkeiten dynamisch kombinieren**, die ein maschinenlesbarer Katalog vorgibt.

Das steht im direkten Widerspruch zum heutigen Code:

- `backend/ai/tools.py` trägt die Kopfzeile „Die sechs und nur die sechs Werkzeuge
  aus Spec §33" und `definitions()` kommentiert ausdrücklich: „eine siebte Funktion
  wäre ein Spec-Verstoss".
- `backend/ai/assistant.py::Intent` kennt genau sechs feste Werte (`WHY_DEVICE`,
  `CHANGES`, `NIGHT_PROBLEMS`, `STABILITY`, `ENERGY`, `VPD`) plus `UNKNOWN`; jede
  Frage wird auf genau einen dieser Werte klassifiziert.
- Spec §33 selbst listete bisher wörtlich genau sechs Funktionsnamen als
  abschließende Aufzählung.

Diese Drei-Wege-Übereinstimmung (Spec, Werkzeugkatalog, Intent-Klassifikation) war
bisher eine bewusste, eng gefasste Sicherheitsgrenze: ein Modell, das nur sechs
namentlich bekannte, streng typisierte Funktionen aufrufen kann, ist leicht
vollständig zu prüfen. Der Grow Coach braucht aber gerade deshalb mehr Fläche, weil
er zwei Bereiche („Meine Anlage", „Mein Grow") frei verbinden und beliebige
Kombinationsfragen beantworten soll (Konzept §3, Beispiel „Warum wird es nachts
immer zu feucht, obwohl meine Klima-Automatik aktiv ist?").

Laut Konzept §11.3 darf die Umsetzung nicht beginnen, bevor diese Spannung
aufgelöst ist. Dieses ADR löst sie auf Entscheidungsebene auf, **ohne** selbst
schon Code zu ändern.

## Entscheidung

**Der Werkzeugkatalog wird von einer festen Aufzählung zu einem erweiterbaren,
backend-registrierten Fähigkeitskatalog.** Die Anzahl der Fähigkeiten ist keine
Sicherheitsgrenze mehr — die Sicherheitsgrenze verschiebt sich auf die
**Eigenschaften jeder einzelnen Fähigkeit**:

1. Jede Fähigkeit hat einen eindeutigen Namen, eine maschinenlesbare Beschreibung,
   ein strikt validiertes Eingabeschema und ein strukturiertes Ausgabeschema.
2. Jede Fähigkeit trägt eine von drei Berechtigungsstufen: **lesen**,
   **vorschlagen** oder **ändern**. Das ist eine Verfeinerung der heutigen,
   informellen Zweiteilung (vier reine Lesewerkzeuge, zwei Schreibwerkzeuge, die
   selbst nur Vorschläge im Zustand `new` anlegen).
3. Der Katalog ist ausschließlich backend-seitig definiert. Das Sprachmodell sieht
   nur, was registriert ist, und kann nichts außerhalb davon aufrufen — das bleibt
   strukturell erzwungen, nicht nur durch Prompt-Anweisung.
4. Fähigkeiten der Stufe **ändern** erzeugen weiterhin nie direkt eine
   Geräteaktion. Der Pfad `AI → Proposed Action → Safety Policy → Automation
   Engine → Device` aus Spec §34 bleibt vollständig unangetastet.
5. Jede Fähigkeit braucht eigene, vom konkreten Sprachmodell unabhängige Tests
   (Konzept §5, jetzt auch Spec §33).

**Was sich ausdrücklich nicht ändert:** kein direkter Gerätetreiber-Zugriff für das
Modell, keine neue Hardware-Aktion ohne Safety Policy und Actuation Gateway, keine
Aufweichung der Audit-Pflicht, keine Änderung an Spec §34–37. Diese Entscheidung
öffnet die **Anzahl und Form** der Werkzeuge, nicht den Sicherheitspfad zur
Hardware.

## Konsequenzen

- Spec §33 ist mit diesem ADR bereits aktualisiert (WP-400): keine feste
  Sechs-Funktionen-Liste mehr, sondern die oben genannten Eigenschaften je
  Fähigkeit.
- `backend/ai/tools.py` (Kopfzeile „sechs und nur sechs Werkzeuge", Kommentar
  „eine siebte Funktion wäre ein Spec-Verstoss") und `backend/ai/assistant.py`
  (`Intent`-Enum mit sechs Werten) sind ab sofort **fachlich veraltete Ist-Grenzen**,
  aber **unverändert lauffähig**. Dieses ADR ändert keine Zeile Code — die
  eigentliche Migration auf den neuen Fähigkeitskatalog ist eine eigene,
  session-große Umsetzungs-WP entlang der vier Ausbaustufen aus
  `docs/product/GROW_COACH_KONZEPT.md` §14, beginnend mit Stufe 1.
- Jede künftige neue Fähigkeit braucht die fünf oben genannten Eigenschaften,
  bevor sie registriert werden darf. Ein Pull Request, der nur eine Funktion ohne
  Berechtigungsstufe oder ohne eigenen Test ergänzt, erfüllt dieses ADR nicht.
- Der Regressionssatz für die Planungsleistung des Modells
  (`docs/product/GROW_COACH_KONZEPT.md` §11.5) wird mit wachsendem Katalog
  wichtiger als bisher, weil „welche Fähigkeit wird wann aufgerufen" nicht mehr
  durch eine feste Sechserliste von Hand überschaubar bleibt.
