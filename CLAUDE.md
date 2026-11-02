# Arbeitsanweisung für KI-Agenten (Bootstrap)

Dieses Repo ist auf **Weiterarbeit über Kontext-/Token-Grenzen hinweg** ausgelegt.
Eine neue Session (Claude, GPT, oder ein Mensch) startet **immer** mit diesen Schritten.

## 1. Einlesen — in dieser Reihenfolge, nichts überspringen

| # | Datei | Zweck |
|---|-------|-------|
| 1 | `CLAUDE.md` (diese Datei) | Spielregeln |
| 2 | `docs/STATUS.md` | **Wo stehen wir gerade?** Einziger Ort für den aktuellen Zustand |
| 4 | `docs/ARCHITECTURE.md` | Ziel-Architektur, Modulgrenzen |
| 5 | `docs/adr/` | Getroffene Entscheidungen (nicht neu diskutieren!) |
| 6 | `docs/SPEC.md` | Fachliche Anforderungen (Original-Vision) |
| 8 | `docs/BETRIEB.md` | Installieren, aktualisieren, ausrollen — **eine** Stelle |
| 9 | `docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md` | Bei Pflanzenintelligenz zuerst: verbindliche Produktrolle und Grenzen |
| 10 | `docs/KI_VISION_HARDWAREPLAN.md` | Hardware und Cloud-/Edge-Planung, dem Produktkonzept untergeordnet |

Die älteren KI-, Kamera- und AI-Modus-Konzepte sind entfernt. Entscheidungshistorie
bleibt in Git nachvollziehbar. Die allgemeinen Regeln zur bestehenden
Steuerungsarchitektur erlauben keinen Aktorpfad aus der Pflanzenintelligenz.

`docs/SPEC.md` ist gross. **Nicht komplett lesen** — nur die Abschnitte, die zum
aktuellen WP gehören. Jedes WP nennt seine Spec-Abschnitte.

## 2. Arbeiten

- Es wird **immer genau ein Arbeitspaket** mit Status `IN_PROGRESS` bearbeitet.
- Steht keins auf `IN_PROGRESS`: das erste `TODO`, dessen Abhängigkeiten `DONE` sind, übernehmen.
- Ein WP ist so geschnitten, dass es in **einer** Session abschliessbar ist.
  Reicht der Kontext nicht: WP aufteilen (WP-012 -> WP-012a/b),
  Teil a fertigstellen, committen, `STATUS.md` schreiben. **Nie halbfertig ohne Commit aufhören.**
- Scope-Disziplin: keine Arbeit an anderen WPs "nebenbei". Entdeckte Aufgaben
  gehen als neues WP mit Status `TODO` in die Aufgabenliste (GitHub Issues).


## 3a. Feature-Prozess (verbindlich, Spec §74)

Die Entwicklung ist **inkrementell**. Es wird nie versucht, die gesamte Plattform
auf einmal zu bauen. Für jedes Feature gilt diese Reihenfolge:

1. Anforderungen definieren
2. Datenmodell festlegen
3. API spezifizieren
4. Tests definieren
5. Backend implementieren
6. Frontend implementieren
7. Simulation bereitstellen
8. Dokumentation erstellen
9. Integration testen
10. **erst danach** das nächste Modul beginnen

**Jedes Hardware-Feature braucht zusätzlich einen Simulation Driver.** Ohne ihn ist
das Feature nicht fertig — die Plattform muss ohne physische Hardware entwickelbar
und automatisch testbar bleiben (§49).

## 3b. Oberfläche: das Standard-Design wiederverwenden (verbindlich)

Die Oberfläche hat ein einheitliches Design. **Neue Funktionen bauen nicht ihr eigenes Layout**,
sondern wiederverwenden, was es schon gibt — vor dem ersten Zeilen Code die ähnlichste
bestehende Ansicht suchen und ihren Aufbau übernehmen:

- Formulare und Karten: `frontend/components/Form.tsx` (`Karte`, `Anlegen`, `Field`, `TextInput`,
  `Select`, `useSubmit`, `EditAktionen`, `FormStatus`) und `Delete.tsx` — keine eigenen Formularelemente.
- Geräteansichten: das Muster der Übersicht in `app/devices/page.tsx` (Rollen-Kacheln, Suche,
  aufklappbare Zeilen mit `Karte`); Anlegen und Bearbeiten teilen sich **ein** Formular
  (`components/DeviceForm.tsx`).
- Listen, Tabs, Kopfzeilen: die CSS-Klassen der Nachbarseiten (`device-overview-*`, `page-col`, `growhead`),
  keine neuen Klassen für Dinge, die es schon gibt.
- Texte: über `<T>`/`t()` mit englischem Eintrag im Wörterbuch (`lib/i18n.tsx`).
- Gibt es für den Fall kein Vorbild, in der Antwort sagen, welches Muster fehlt — nicht still ein neues erfinden.

Ein Reiter oder eine Seite, die neben den Nachbarn wie ein Fremdkörper aussieht, ist nicht fertig.

## 3c. Redesign-Entwurf (nur Mock-up)

Der Redesign-Entwurf liegt in `docs/design/redesign-2026/` (Einstieg: `README.md` dort).
Er ist ein eigenständiger Prototyp mit Beispieldaten. Designarbeit daran findet **nur in
diesem Ordner** statt; `frontend/` wird dafür erst angefasst, wenn ein eigenes Umsetzungs-WP
(ab WP-526) das beauftragt. Bis dahin gilt für die produktive Oberfläche weiter Abschnitt 3b.

## 3. Definition of Done pro Arbeitspaket

1. Code implementiert, alle Akzeptanzkriterien des WP erfüllt.
2. Tests vorhanden und grün (`scripts/check.sh`).
3. Betroffene Doku aktualisiert (README, ARCHITECTURE, ggf. neues ADR). Bei Oberflächenarbeit: Standard-Design
   nach Abschnitt 3b verwendet.
4. `docs/STATUS.md` neu geschrieben (Template unten).
5. `docs/CHANGELOG.md` ergänzt.
6. Commit + `git push origin main`.
9. **Deployment**: nur wenn der Benutzer es verlangt, mit `scripts/deploy.sh` (nur von
   `main`, Skript vorher lesen, siehe `DEPLOY.md`). Sonst bleibt das WP "wartend", bis
   mehrere WPs zusammen deployed werden.

## 4. Commit-Regeln

- **Nach jeder abgeschlossenen Änderung committen und pushen.** Kein Arbeitsstand
  bleibt uncommitted, wenn eine Session endet.
- Format: `WP-007: kurze Beschreibung im Imperativ`
- Bei Zwischenständen innerhalb eines WP: `WP-007: wip — <was fehlt noch>`
  und `STATUS.md` muss den genauen Wiedereinstiegspunkt nennen.
- Push: `git push origin main` (Deploy Key ist in `core.sshCommand` konfiguriert).

## 5. Template für `docs/STATUS.md`

```markdown
# STATUS
Stand: <ISO-Datum> · Commit: <kurzer Hash>

## Aktuelles Arbeitspaket
WP-XXX — <Titel>  ·  Status: <IN_PROGRESS|blockiert>

## Was ist fertig
- ...

## Was fehlt in diesem WP noch (Wiedereinstiegspunkt)
1. Konkreter nächster Schritt, mit Dateipfad
2. ...

## Nächste WPs danach
WP-YYY, WP-ZZZ

## Offene Fragen an den Benutzer
- ...

## Fallen / Kontext, der nicht im Code steht
- ...
```

## 6. Grundsätze aus der Spec, die für **jede** Codezeile gelten

- **Local First** — Kernfunktion läuft ohne Internet/Cloud.
- **Hardware-agnostisch** — nie ein Gerät direkt in Logik verdrahten, immer über Treiber.
- **Explainable** — jede automatische Aktion wird mit Begründung persistiert.
- **Safety first** — kein Pfad von AI zur Hardware ohne Safety Policy Engine.
- **Simulation Mode** — alles muss ohne echte Hardware lauffähig und testbar sein.
- Zielwerte, Grenzen, Profile: **niemals hardcoden**, immer Konfiguration/DB.

## 7. Mehrfach-Agenten-Regel (Claude, ChatGPT, andere KI-Werkzeuge)

Mehrere KI-Accounts (Claude, ChatGPT/Codex, …) arbeiten **nacheinander** im selben
Ordner `/home/<user>/motherplant.io` auf diesem Server (per SSH). Es gilt das
**Ein-Branch-Modell**:

- Es gibt **nur `main`**. Keine Feature-Branches, keine Worktrees, keine Pull Requests.
  Wer einen Branch anlegt, hinterlässt verlorene Arbeit — das ist ausdrücklich verboten
  (auch wenn ein Werkzeug von sich aus `claude/…` oder `codex/…` vorschlägt).
- **Immer nur ein Agent gleichzeitig.** Ein Wechsel findet nur statt, wenn der
  vorherige Agent fertig ist (siehe „Übergabe“).
- `main` ist nach jeder Änderung committet und gepusht; `HEAD == origin/main`.

### Rechenleistung (jeder Agent)

Der Entwicklungs-Host hat 12 Kerne. **Alles parallel ausführen, was geht:** `scripts/check.sh`
nutzt per Vorgabe alle Kerne (`CHECK_JOBS` nicht herabsetzen), gezielte pytest-Läufe mit
`-n auto`/`-n 8`, unabhängige Tool-Aufrufe gleichzeitig starten. Speicherplatz: Docker liegt
auf `/home` (siehe docs/DEVELOPMENT.md), nicht auf der kleinen Root-Platte.

### Start (jeder Agent, immer zuerst)

1. `bash scripts/agent_status.sh` — zeigt Branch, Abstand zu `origin/main`,
   uncommittete Änderungen, Fremd-Branches und den Wiedereinstiegspunkt.
   **Nicht blind anfangen.** Meldet das Skript Probleme (uncommittet, unpushed,
   Fremd-Branch): zuerst klären, dem Benutzer sagen, nichts überschreiben.
2. Danach die Einlesung nach Abschnitt 1.

### Während der Arbeit

- Auf `main` arbeiten, kleine Commits, nach jedem sinnvollen Schritt `git push origin main`.
- `docs/STATUS.md` nach jedem bedeutsamen Zwischenstand aktualisieren (Wiedereinstiegspunkt).
- Uncommittete Änderungen nie über das Sitzungsende hinaus. Ausnahme: in STATUS.md
  ausdrücklich als Zwischenstand kennzeichnen.

### Übergabe (Ende jeder Sitzung, auch bei nahendem Token-Limit)

1. `scripts/check.sh` (mindestens `check.sh fast`).
2. `docs/STATUS.md` (mit Commit-Hash) aktualisieren.
3. `git add … && git commit && git push origin main`.
4. `bash scripts/agent_status.sh` muss sauber sein: nichts uncommittet, Voraus/Zurück 0/0,
   keine Fremd-Branches. Erst dann ist der Wechsel erlaubt.

Der Benutzer sagt dem alten Agent vor dem Wechsel: „Übergabe machen“ — das löst
genau diese vier Schritte aus. Dem neuen Agent: „Führe `scripts/agent_status.sh` aus
und lies CLAUDE.md.“

### Wenn etwas nicht stimmt

- Uncommittete Änderungen einer früheren Sitzung: prüfen, verstehen, committen oder
  bewusst verwerfen lassen — **nie stillschweigend überschreiben**.
- Fremd-Branch gefunden: nicht weiterarbeiten darauf. Dem Benutzer melden; Inhalt
  wird per Cherry-Pick nach `main` übernommen oder als Tag `archive/…` gesichert.
- `AGENTS.md` ist ein Symlink auf diese Datei (für Codex/ChatGPT) — nur `CLAUDE.md` bearbeiten.
