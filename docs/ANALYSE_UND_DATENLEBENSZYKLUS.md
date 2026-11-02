# Analyse, Ableitungen und Datenlebenszyklus

Stand: 16. September 2026. Dieses Dokument beschreibt den aktuellen Laufzeitcode.

## Die kurze Antwort auf die Stufenfrage

Die Anlage beginnt **nicht erst auf Automatikstufe 2** mit der Analyse. Für jeden
aktiven Grow laufen bereits unabhängig von der Automatikstufe:

- das Speichern von Messwerten,
- die Suche nach auffälligen Mustern („Beobachtungen“),
- rechnerische Prognosen,
- die Wirkungsmessung nach geeigneten Geräteaktionen und
- das Lernen grow- und gerätespezifischer Wirkungen.

Stufe 2 schaltet eine andere Verarbeitungsebene frei: Aus vorhandenen Daten und
Beobachtungen dürfen nun **Empfehlungen** entstehen. Eine Empfehlung ergänzt eine
Beobachtung um eine mögliche Handlung. Diese Trennung ist wichtig:

```mermaid
flowchart LR
    A[Messwerte und Geräteaktionen] --> B[Analyse]
    B --> C[Beobachtung]
    B --> D[Prognose]
    B --> E[Gelernte Gerätewirkung]
    C --> F{Automatikstufe mindestens 2?}
    D --> F
    E --> F
    F -->|Nein| G[Keine neue Empfehlung]
    F -->|Ja| H[Empfehlung mit Begründung]
    H --> I{Stufe und Art der Empfehlung}
    I -->|Stufe 2| J[Mensch setzt sie selbst um]
    I -->|ab Stufe 3| K[Ausführung nach Freigabe möglich]
    I -->|ab Stufe 4| L[Bestimmte Geräteaktionen automatisch möglich]
```

Damit lautet die präzise Einordnung:

| Stufe | Daten sammeln | Analysieren und Ableitungen speichern | Neue Empfehlungen | Regeln dürfen handeln |
|---|---|---|---|---|
| 0 | Ja | Ja | Nein | Nein |
| 1 | Ja | Ja | Nein | Ja |
| 2 | Ja | Ja | Ja | Ja |
| 3–5 | Ja | Ja | Ja | Ja |

Der Unterschied zwischen 0 und 1 ist im aktuellen Code daher hauptsächlich die
Erlaubnis für bereits aktive Regeln. Der ältere Name „Insights“ für Stufe 1 lässt
fälschlich vermuten, die Analyse beginne dort. Das tut sie nicht.

## Was ist eine „Ableitung“?

Der Begriff ist kein einzelner Datentyp. Im System entstehen verschiedene Ergebnisse
mit unterschiedlichen Aufgaben:

| Ergebnis | Bedeutung | Speicherung |
|---|---|---|
| Beobachtung / Insight | Ein auffälliges Muster, z. B. ungewöhnlicher Anstieg oder ausbleibende Gerätewirkung | Eigene Datenbankzeile mit Text, Belegen, Zeitraum, Vorkommen und Softwareversion |
| Prognose | Überprüfbare Aussage, ob eine Messgröße voraussichtlich ihr Zielband verlässt | Eigene Datenbankzeile mit Vorhersage, Zielzeitpunkt und späterer Treffer-/Fehlerbewertung |
| Empfehlung | Beobachtung plus mögliche Handlung, Risiko, erwartetes Ergebnis und gegebenenfalls konkrete Aktion oder Regel | Eigene Datenbankzeile mit Statusverlauf |
| Gelernte Wirkung | Gemessener Zusammenhang zwischen einer Ausgangsänderung und einer Messgröße für Grow und Gerät | Eine aktuelle Modellzeile je Grow, Gerät und Messgröße |
| Aktionswirkung | Vorher-/Nachher-Messung einer ausgeführten Geräteaktion | Im zugehörigen Audit-Eintrag |

Diese Verfahren sind überwiegend fest programmierte Statistik und Fachlogik. Sie
benötigen kein Sprachmodell. Ein externer oder lokaler KI-Anbieter kommt nur bei den
dafür vorgesehenen modellgestützten Funktionen hinzu.

## Wie oft wird analysiert?

Für aktive Grows läuft die Musteranalyse standardmäßig alle zehn Minuten. In demselben
Lauf entstehen Prognosen und – ab Stufe 2 – Empfehlungen. Ab Stufe 4 folgt danach der
Empfehlungs-Autopilot.

Die Wirkung ausgeführter Aktionen wird in einem eigenen Takt von einer Minute geprüft,
weil dafür erst spätere Messwerte vorliegen müssen. Sobald neue Wirkungen bewertet
wurden, werden die gelernten Wirkungsmodelle des betroffenen Grows automatisch neu aus
dem Audit-Protokoll berechnet. Der Knopf „Jetzt neu lernen“ wiederholt diese Berechnung
manuell; er startet keinen grundsätzlich anderen Lernprozess.

## Sind die gespeicherten Ableitungen begrenzt?

Es gibt keine einheitliche Obergrenze für alle Ableitungen. Die Datentypen verhalten
sich unterschiedlich:

- **Beobachtungen:** Ein anhaltender gleicher Befund wird nicht alle zehn Minuten neu
  angelegt. Der offene Eintrag wird aktualisiert und zählt seine Vorkommen. Ist der
  Zustand vorbei, wird er geschlossen und als Grow-Historie behalten.
- **Prognosen:** Für dieselbe Messgröße entsteht höchstens eine Prognose pro Stunde.
  Fällige Prognosen werden später als Treffer, Fehler oder „keine Daten“ bewertet und
  bleiben gespeichert.
- **Empfehlungen:** Ein gleicher noch offener Vorschlag wird aktualisiert. Bereits
  entschiedene Vorschläge werden nicht umgeschrieben; tritt die Situation später erneut
  auf, kann ein neuer Eintrag entstehen.
- **Gelernte Wirkungen:** Es gibt genau eine Modellzeile je Kombination aus Grow,
  Gerät und Messgröße. Ein Lernlauf überschreibt sie mit dem aktuellen Ergebnis oder
  entfernt sie, wenn die Grundlage nicht mehr ausreicht.
- **Aktionsprotokoll:** Geräteaktionen und ihre gemessenen Wirkungen bleiben Teil der
  Historie. Aus diesem Protokoll werden die Wirkungsmodelle neu berechnet.

Die Rechenverfahren verwenden begrenzte Betrachtungsfenster, beispielsweise sieben
Tage für bestimmte Baselines oder eine Stunde Vorhersagehorizont. Das ist von der
Speicherdauer zu unterscheiden: Ein geschlossenes Ergebnis wird dadurch nicht
automatisch gelöscht.

## Was passiert beim Abschließen, Abbrechen und Löschen eines Grows?

### Abschließen oder abbrechen

Der Grow bleibt vollständig erhalten und nachlesbar. Seine Messwerte, Beobachtungen,
Prognosen, Empfehlungen, Regeln, Aktionsprotokolle und gelernten Wirkungen bleiben in
der Anwendung. Die periodischen Analyse- und Empfehlungsläufe bearbeiten nur aktive
Grows und erzeugen für den abgeschlossenen Grow keine neuen Ergebnisse.

### Dauerhaft löschen über die Oberfläche

Der normale Löschdialog verlangt zuerst „abschließen“ oder „abbrechen“, zeigt den
Löschumfang, verlangt den vollständigen Grow-Namen und verwendet anschließend die
vollständige Löschung. Dabei werden alle Datenbanktabellen mit dieser Grow-ID sowie
zugehörige Messwert-Aggregate und Bilddateien entfernt. Dazu gehören insbesondere:

- Messwerte, Kennzahlen und Phasen,
- Beobachtungen, Prognosen und Empfehlungen,
- gelernte Wirkungsmodelle,
- Automationsregeln und Grow-Ereignisse,
- Audit-/Aktionsprotokolle dieses Grows,
- Bilder und Bildauswertungen.

Sensoren, Kameras und Geräte sind wiederverwendbare Hardware. Sie bleiben erhalten,
verlieren ihre Grow-Zuordnung und werden deaktiviert.

Eine reine Nutzungszeile über einen kostenpflichtigen oder gezählten KI-Modellaufruf
bleibt ohne Grow-Zuordnung bestehen. Sie enthält weder Frage noch Antwort, Messwert oder
inhaltliche Ableitung, sondern nur Oberfläche, Anbieter, Modell, Zeitpunkt und
Abrechnungsstatus. Bereits versandte Nachrichten, heruntergeladene Exporte und externe
Backups liegen außerhalb der Anwendungslöschung.

```mermaid
flowchart TD
    A[Grow nicht mehr aktiv nutzen] --> B{Was soll geschehen?}
    B -->|Abschließen oder abbrechen| C[Alles bleibt nachlesbar]
    B -->|Dauerhaft löschen| D[Growbezogene Inhalte und Ableitungen löschen]
    D --> E[Hardware lösen und deaktivieren]
    D --> F[Medien aus dem Anwendungsspeicher entfernen]
    D --> G[Reine KI-Nutzungszeile ohne Grow-Bezug behalten]
```

## Konsequenz für die Produktbegriffe

Die Stufen sollten nicht so erklärt werden, als schalteten sie nacheinander
„Datensammlung“, „Analyse“ und „Denken“ ein. Der verständlichere Zusammenhang lautet:

- Die Anlage beobachtet und lernt im Hintergrund, solange der Grow aktiv ist.
- Die Automatikstufe bestimmt, **welche Handlung daraus entstehen darf**.
- Stufe 0 verhindert automatische Gerätehandlungen.
- Stufe 1 erlaubt eingerichtete Regeln.
- Stufe 2 erlaubt neue Empfehlungen.
- Ab Stufe 3 wird die Umsetzung dieser Empfehlungen schrittweise freigegeben.

## Codegrundlagen

- Analyseablauf: `backend/api/main.py::_insight_loop`
- Beobachtungen: `backend/ai/insights.py`
- Prognosen: `backend/ai/forecasts.py`
- Empfehlungen und Stufenschranke: `backend/ai/recommendations.py`
- Wirkungsmessung: `backend/automation/effects.py`
- Gelernte Wirkungen: `backend/ai/digital_twin.py`
- Vollständige Löschung: `backend/grow/deletion.py`
- Löschdialog: `frontend/app/grows/page.tsx`

