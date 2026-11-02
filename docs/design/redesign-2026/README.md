# Redesign 2026 — interaktiver Entwurf (nur Mock-up)

Stand: 2026-09-29 · WP-525 · Status: **Entwurf, nicht in der Anwendung umgesetzt**

Dieser Ordner enthält den High-Fidelity-Entwurf für ein Redesign der Oberfläche.
Er ist ein **eigenständiger Prototyp mit Beispieldaten**. Er ruft keine API auf, hat keine
Anmeldung und keine Geschäftslogik und ist von `frontend/` vollständig getrennt.

> **Regel:** Designarbeit am Redesign findet nur in diesem Ordner statt. `frontend/` wird
> erst angefasst, wenn ein eigenes Umsetzungs-WP das beauftragt (WP-526 ff.). Bis dahin gilt für die produktive Oberfläche weiter CLAUDE.md Abschnitt 3b.

## Einstieg für eine neue Sitzung (Mensch oder KI)

1. Diese Datei lesen.
2. `KONZEPT.md` — Analyse, Informationsarchitektur, UX-Entscheidungen, offene Fragen.
3. `DESIGNSYSTEM.md` — Farben, Schrift, Raster, Komponenten mit Klassennamen.
4. `ZUSTAENDE.md` — alle simulierten Zustände und wie man sie auslöst.
5. Erst dann `mockup/` öffnen.

## Wo die Wahrheit liegt

| Was | Ort |
|---|---|
| Quelle des Entwurfs | `mockup/` in diesem Repo (versioniert) |
| Ansehen und Durchklicken | Claude-Design-Artefakt https://claude.ai/artifact/LdVhFGrJYuNHMMJNZ7aspR (privat, nur für Thomas; teilen über das Share-Menü) |
| Design-Tokens und Komponenten-CSS | `mockup/mp.css` |
| Prototyp-Logik und Beispieldaten | `mockup/Main.dc.html` (Skriptteil unten) |

Das Artefakt ist eine **Kopie** von `mockup/`. Weicht es ab, gilt nach Rücksprache mit dem
Benutzer die neuere Fassung; danach beide wieder angleichen. Wer im Artefakt ändert (z. B.
direkt im Canvas-Editor), überträgt die Dateien anschließend nach `mockup/` und committet.

## Aufbau von `mockup/`

Die Dateien sind im Format „Design Component“ (`.dc.html`) des Claude-Design-Canvas
geschrieben: HTML mit `{{platzhalter}}`, `<sc-if>`, `<sc-for>` und einer Klasse
`Component extends DCLogic`, deren `renderVals()` alle Werte und Handler liefert.
Außerhalb des Canvas laufen sie nicht direkt im Browser (die Laufzeit `support.js`
stellt der Canvas). Lesen und Bearbeiten geht mit jedem Editor.

| Datei | Inhalt |
|---|---|
| `Main.dc.html` | **Der gesamte Prototyp.** Eine Komponente, die sich über die Eigenschaft `device` (`desktop`/`tablet`/`phone`) als Desktop, Tablet oder Smartphone darstellt. Enthält Navigation, alle Seiten, Befehlspalette, Formular, Rückmeldungen und die Beispieldaten (`GROWS`, `QUANTS`, `DEVICES`, `EVENTS`, `MEHR`). |
| `Desktop*.dc.html`, `Tablet*.dc.html`, `Phone*.dc.html` | Dünne Hüllen: binden `Main` per `<dc-import>` mit Startansicht (`start`, `start-quant`, `start-dev`, `start-detail`, `start-log`) ein. Keine eigene Logik. |
| `Designsystem.dc.html` | Statische Übersicht des Designsystems. |
| `Konzept.dc.html` | Informationsarchitektur, Kernabläufe, Zustandsmatrix als Board. |
| `mp.css` | Alle Tokens (`.mp` hell, `.mp.dark` dunkel) und Komponentenklassen; Layout-Varianten über `.lay-tablet` / `.lay-phone`. |
| `canvas.json` | Anordnung der Boards auf dem Canvas. |

**Standard-Farbschema ist dunkel („Nachtwald“)** — per Benutzerentscheid vom 2026-09-29.
Technisch: `dark` ist in allen Boards per Vorgabe `true`; die helle Variante „Kalk“ ist
gleichwertig und über den Umschalter erreichbar. Die Token-Blöcke in `mp.css` heißen noch
`.mp` (hell) und `.mp.dark` (dunkel) — beim Umsetzen sollte Dunkel die Basis werden.

## Änderungen am Entwurf — so geht's

1. Datei in `mockup/` bearbeiten. Neue Seite oder Zustand → in `Main.dc.html`
   (Markup-Abschnitt mit `<!-- ═════ NAME ═════ -->` suchen, Werte in `renderVals()`).
2. Formatregeln, die sonst still scheitern: Platzhalter sind nur Pfade (`{{a.b}}`), keine
   Ausdrücke; alles Berechnete in `renderVals()`; jedes Element schließen, Attribute quoten;
   `<sc-for>` nicht in `<table>`/`<svg>` (daher Tabellen als CSS-Grid).
3. Ins Artefakt veröffentlichen (Claude: Artifact-Tool mit `url` oben, `root` = Ordner, der
   `project/` enthält; Dateien unter `project/…`). Andere Werkzeuge: Datei an Thomas geben.
4. `KONZEPT.md`/`ZUSTAENDE.md`/`DESIGNSYSTEM.md` nachziehen, committen, pushen.

## Nicht im Entwurf

Vorlagen-Editor, Regeln, Knoten, Sensoren-Zuordnung, Backup, Anlegen von Geräten/Grows,
Anmeldung, Mehrsprachigkeit (`<T>`/`t()`), echte Kamerabilder. Diese Einträge melden im
Prototyp „nicht ausgearbeitet“.
