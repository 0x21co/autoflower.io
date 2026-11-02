# ADR-0020 — Phasen-Templates bekommen eine eigene Tabelle, kein `ProfileKind`

**Datum:** 2026-09-01 · **Status:** akzeptiert · **Spec:** §12, §13 · **WP:** 082

## Kontext

Der AI-Modus (Entwurf `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md`) braucht eine **mitgelieferte,
wiederverwendbare Phasenbibliothek**: der Benutzer sagt „ich habe den Samen eingesetzt",
und die Anlage weiss ab da, welche Zielwerte in welcher Phase gelten.

Es gibt bereits `GrowProfile` mit `kind: ProfileKind` und `is_template: bool`, und dessen
`data` enthält **schon heute** eine Phasenliste mit Zielbereichen. Die naheliegende
Lösung wäre also `ProfileKind.PHASES` — eine Zeile Enum statt einer Migration.

Sie wurde geprüft und verworfen.

## Entscheidung

Phasen-Templates bekommen eine eigene Tabelle `phase_template` mit eigenem Modul
(`grow/phase_templates.py`), eigenem YAML-`kind` und eigenem Endpunkt-Präfix.

## Begründung

**Ein Profil und ein Template beantworten verschiedene Fragen.** `grow/profiles.py` sagt
es im Modulkopf: ein Profil ist ein Rezept für eine **Anlage** — „Indoor Soil, 60×60,
200 W LED" — und bringt Zonen und die geräteunabhängigen Sicherheitsgrenzen mit. Ein
Phasen-Template beschreibt nur den **Verlauf** und wird an einer anderen Stelle im
Arbeitsablauf gewählt: beim Anlegen eines Grows, nicht beim Einrichten der Box.

**`data` würde je nach `kind` verschieden gelesen.** Das ist der technische Kern. Ein
Template braucht Felder, die ein Profil nicht hat und nie haben wird: `ramps` je Phase,
`priority` je Zielgrösse, `key` je Phase (das Profil kennt nur `name`). Ein Profil
braucht `zones`, die ein Template nie hat. Eine gemeinsame Spalte mit zwei
Lesearten ist genau die Konstruktion, bei der ein Feld irgendwann in der falschen Hälfte
landet und still ignoriert wird.

**Die Lebenszyklen sind verschieden.** Templates werden **mitgeliefert** (`is_system`),
sind gegen Löschen geschützt und werden vom Seed eingespielt. Profile entstehen aus einem
gelaufenen Grow (`POST /profiles/from-grow/{id}`) — der wichtigste Weg, wie ein Profil
überhaupt entsteht. Ein `is_system`-Flag an `GrowProfile` hätte für die überwiegende
Mehrheit der Zeilen keine Bedeutung.

**Die Auswahl wäre unbrauchbar.** `GET /profiles?templates_only=true` müsste nach `kind`
**und** `is_template` filtern und lieferte trotzdem eine Liste, in der Rezepte für
Anlagen und Rezepte für Verläufe nebeneinanderstehen. Ein Benutzer, der einen Grow
anlegt, will die zweite Sorte sehen.

## Was das kostet

Eine Migration, eine Tabelle, ein Modul und ein Endpunkt-Präfix mehr — und eine echte
Doppelung: `validate`, `to_yaml`, `from_yaml` und `ApplyReport` sehen in beiden Modulen
ähnlich aus.

**Die Doppelung wurde dort aufgelöst, wo sie gefährlich ist, und dort belassen, wo sie
harmlos ist.** Aufgelöst beim YAML-Schreiber: er ist die Antwort auf einen echten
Datenverlust (`off: 18:00` wird von YAML 1.1 als **1080** gelesen), dieselbe Falle hat
das Projekt dreimal getroffen, und eine Kopie wäre die vierte gewesen. Er heisst jetzt
`grow.profiles.Dumper` und wird importiert. Belassen bei `validate`: die beiden prüfen
verschiedene Formate, und eine gemeinsame Funktion mit `if kind == …` wäre wieder die
Konstruktion, die diese Entscheidung vermeiden soll.

`ApplyReport` wird geteilt — es ist eine reine Datenstruktur ohne Formatwissen.

## Folgen

* `phase_template(key, version)` ist eindeutig. Eine neue Fassung überschreibt nicht,
  sondern wird Version 2 — ein Grow zieht **Kopien**, und für einen abgeschlossenen Grow
  muss sich später noch sagen lassen, mit welchen Werten er gefahren wurde.
* `GrowPhase.template_key` ist reine Herkunft und **bewusst kein Fremdschlüssel**.
* Mitgelieferte Templates liegen als YAML in `backend/grow/templates/`, nicht als
  Python-Konstanten (CLAUDE.md §6). Damit gehen sie denselben Weg wie eine Datei, die
  ein Benutzer einspielt — dasselbe Format, dieselben Prüfungen.
* Sollte sich die Doppelung im Betrieb als grösser erweisen als hier angenommen, ist der
  Rückweg offen: `data` beider Tabellen ist JSON, eine Zusammenführung wäre eine
  Migration ohne Datenverlust.

## Alternativen

**`ProfileKind.PHASES`** — verworfen, Begründung oben.

**Templates nur als Dateien, ohne Tabelle.** Verlockend, weil die mitgelieferten ohnehin
Dateien sind. Verworfen: ein Benutzer soll eigene Templates anlegen und teilen können
(§13), und dafür braucht es einen Speicher, den die Anwendung schreibt — ein Verzeichnis
im Container ist keiner.
