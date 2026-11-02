# Redesign 2026 — Konzept

Stand: 2026-09-29 · gehört zu `README.md` in diesem Ordner. Baut auf
`docs/design/INFORMATIONSARCHITEKTUR_BENUTZERWEGE.md` (WP-518) auf und ersetzt sie nicht.

## 1. Bestandsaufnahme der heutigen Oberfläche

Grundlage: `frontend/components/Chrome.tsx`, `frontend/app/mehr/page.tsx`,
`frontend/app/globals.css`, WP-518/519.

**Nutzergruppen:** Ein Betreiber (Hobby bis semiprofessionell), der täglich kurz
nachschaut und einträgt; derselbe Betreiber selten als Einrichter (Hardware, Regeln,
Sicherheit, Backup).

**Häufigste Aufgaben:** Zustand prüfen, auffälligen Wert verstehen, Gießen/Düngen
eintragen, Gerät prüfen/schalten, Verlauf durchsehen, Kamerabild ansehen.

**Probleme**
- „Mehr“ ist eine flache Linkliste mit ~15 Zielen in fünf Gruppen.
- Geräte stecken in Klappkarten; Bedienung, technische Daten und Konfiguration liegen in
  derselben Karte.
- Grow-Einstellungen sind eine lange Kartenfolge (`/setup?bereich=grow`).
- Direktlinks tragen Grow und Messwert nur teilweise.
- Automatische Aktionen werden in der Oberfläche kaum erklärt, obwohl das Backend
  Begründungen speichert.
- Einheitlich dunkles, flaches Erscheinungsbild, wenig Hierarchie zwischen Flächen.

**Muss erhalten bleiben:** alle sechs Hauptpunkte inkl. Kamera (WP-524), Sicherheitsgrenzen
und gesperrte Aktionen bei unbekanntem Zustand, Unterscheidung „Von dir“/„Automatisch“,
alle Ziele aus „Mehr“, Hell/Dunkel, Sprachwahl.

## 2. Designrichtung

„Nachtwald“: tiefer, grünstichiger Nachtgrund, helles Waldgrün als einzige Akzentfarbe,
Warnung orange, Störung rot. Titel und Messwerte in Fraunces (Serife, tabellarische
Ziffern), Bedienung in Instrument Sans. Status immer mit Text und Form, nie nur Farbe.
Details: `DESIGNSYSTEM.md`.

## 3. Informationsarchitektur

| Bereich | Frage | Inhalt | bisher |
|---|---|---|---|
| Heute | Was ist jetzt wichtig? | Grow-Status mit Phasenband, „Braucht Aufmerksamkeit“, 6 Klima-Kacheln, Geräte-Zähler, Zuletzt passiert | Überblick |
| Grow | Wie geht es diesem Durchlauf? | Reiter Klima (Liste + Detail mit Erklärung und Verlauf) und Phasen & Ziele | Grow, Alle Messwerte, Zielbereiche |
| Kamera | Wie sieht es aus? | Live-Bild, Zeitraffer-Regler, Tagesbilder, Aufnahme | Kamera, Bilder |
| Geräte | Was läuft, was nicht? | Filter (Suche/Rolle/Zustand), Liste nach Rolle, Detail mit Schalter, Status/Verlauf/Konfiguration | Geräte, Setup › Hardware |
| Verlauf | Was ist passiert? | Zeitleiste/Tabelle, Suche, Quelle, Art-Filter, 25er-Seiten, 7-Tage-Zusammenfassung | Verlauf |
| Mehr | Selten, aber auffindbar | 6 Gruppen (Grows, Auswertung, Anlage, Sicherheit, Automation, System), Suche, Sprungmarken | Mehr |

**Immer da:** Befehlspalette (Strg+K), Grow-Auswahl im Kopf, Brotkrumen, „Ereignis
eintragen“ (Drawer, am Smartphone Bottom Sheet), Rückmeldung mit Rückgängig.

**Smartphone:** Tab-Leiste Heute, Grow, Verlauf, Geräte, Mehr; Schnellknopf „Eintragen“
auf Heute und Verlauf; Liste → Detail als eigene Seite mit Zurück-Pfeil; Kamera unter
Mehr › Grows.

## 4. Wichtigste UX-Entscheidungen

1. **Master-Detail statt Klappkarten** (Klima, Geräte): Auswahl bleibt sichtbar, kein Suchen
   nach der offenen Karte, Detail ohne weiteren Klick bedienbar.
2. **„Braucht Aufmerksamkeit“ mit Handlung:** jede Abweichung nennt, was die Anlage schon
   tut, und bietet den nächsten Schritt.
3. **Automatik erklärt sich:** Regelname, Messwert und Zeitpunkt im Klima- und
   Gerätedetail (Grundsatz „Explainable“).
4. **Sicherheit sichtbar:** Unbekannter Zustand oder fehlende Verbindung sperrt Schalter mit
   Begründung; nie ein blinder Befehl. Manuelles Schalten pausiert die Automatik sichtbar.
5. **Filter sind sichtbar und zurücksetzbar**, mit Zählern pro Art.
6. **Eintragen mit Vorbelegung:** letzte Menge, aktueller Grow, jetzt; Fehler direkt am Feld.
7. **Befehlspalette** macht Seltenes schnell erreichbar, ohne die Navigation zu verlängern.

## 5. Kernabläufe (im Prototyp klickbar)

| Ablauf | Weg | Klicks (bisher) |
|---|---|---|
| Gegossen eintragen | Heute → Gegossen → Speichern → „Im Verlauf ansehen“ | 2 (4) |
| Auffälligen Wert verstehen | Kachel → Klima-Detail mit Erklärung → Luftentfeuchter öffnen | 1–2 (3 + Aufklappen) |
| Gerät prüfen und schalten | Geräte → Gerät → Schalter → Bestätigung/Rückgängig | 3 (3 + Aufklappen) |
| Seltene Einstellung finden | Strg+K → „backup“ → Enter | 1 Kürzel |
| Verlauf eingrenzen | Verlauf → Von dir → Gießen → Filter zurücksetzen | 2 (nicht möglich) |

## 6. Offene Fragen und Annahmen für die Umsetzung

1. Kamera am Smartphone unter „Mehr“ (fünf Tabs) — passt das, oder soll Verlauf dorthin?
2. Geräte gelten anlagenweit, nicht pro Grow (wie WP-518).
3. „Manuelles Schalten pausiert die Automatik 30 min“ ist **erfunden**; die echte Regel muss
   aus der Safety-/Automatik-Logik kommen.
4. Optimistische Rückmeldung „vom Gerät bestätigt“ setzt voraus, dass die API die
   Bestätigung liefert (Aktuationspfad WP-507).
5. Ereignisse mit pH/EC als eigene Felder brauchen Datenmodellprüfung (heute: Titel/Notiz).
6. Schriften Fraunces/Instrument Sans müssen lokal ausgeliefert werden (Local First, kein
   Google-Fonts-Abruf im Betrieb).
7. Mehrsprachigkeit: alle Texte im Entwurf sind deutsch fest; Umsetzung über `<T>`/`t()`.
8. Verhältnis zu CLAUDE.md 3b: Das Redesign ersetzt die bestehenden Komponenten
   (`Form.tsx`, `device-overview-*`) nicht still — die Umsetzung braucht ein ADR, das die
   neue Komponentenbasis festlegt.
9. Alle Beispieldaten (Sorten, Werte, ~200 Verlaufseinträge, Zelt Süd) sind erfunden.
