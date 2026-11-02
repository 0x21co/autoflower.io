# ADR-0015 — Plattform-Updates: ein Befehl, kein Automatismus

**Datum:** 2026-08-28 · **Status:** akzeptiert · **Spec:** §59 · **WP:** 039c

## Kontext

Spec §59 nennt für die Plattform „Docker Update … Migrationen automatisch". Der Code
widerspricht dem seit WP-002/WP-003 wörtlich: `backend/api/main.py` prüft beim Start, ob das
Schema zur Anwendung passt, und bricht mit einer eigenen `SchemaMissingError` ab, statt selbst
zu migrieren. Der Docstring dort nennt schon den Grund: „eine Anwendung, die im Betrieb selbst
migriert, ändert das Schema in dem Moment, in dem am wenigsten jemand hinsieht."

Dieses Paket (WP-039c) sollte den Update-Pfad dokumentieren und musste zuerst diesen
Widerspruch auflösen, nicht stillschweigend übergehen.

## Entscheidung

**„Automatisch" heisst: ein einziger, dokumentierter Befehl — nicht ein Vorgang, der beim
Hochfahren unbeaufsichtigt passiert.**

Ein Plattform-Update ist:

```bash
git pull
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
```

Vier Zeilen, keine Bestätigung je Migration, kein manuelles Nachschlagen, welche Revision als
nächstes kommt — das ist, was „automatisch" für den Benutzer bedeuten sollte. Was **nicht**
passiert: das Backend migriert nicht von sich aus beim Start. Der Unterschied ist nicht
Bequemlichkeit gegen Sicherheit, sondern **wo der Moment liegt, in dem jemand hinsieht**. Ein
Update, das der Betreiber auslöst, hat einen Betreiber, der gerade auf den Bildschirm schaut.
Ein Neustart nach einem Stromausfall um drei Uhr nachts hat keinen.

## Downgrade

```bash
docker compose -f docker/docker-compose.yml exec backend alembic downgrade <vorherige-revision>
git checkout <vorheriger-commit>
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

**Gemessen, nicht angenommen:** die komplette Kette aller 21 Migrationen (Stand WP-039a) läuft
in einer isolierten Wegwerf-Datenbank vollständig durch — `upgrade head`, `downgrade base`,
erneut `upgrade head`, ohne Fehler. Jede Migration in diesem Projekt hat eine funktionierende
`downgrade()`; das ist damit kein Versprechen mehr, sondern geprüft.

**Ein Downgrade verwirft Daten, die unter dem neueren Schema entstanden sind — das wird nicht
schöngeredet.** Migration 0021 (WP-039a) etwa löscht beim Zurückrollen die
`firmware_release`-Tabelle mitsamt allen seither registrierten Releases. Ein Downgrade ist der
richtige Weg, ein fehlerhaftes Release der *Software* rückgängig zu machen, nicht ein Weg,
Daten zu bewahren, die in der Zwischenzeit entstanden sind.

## Kein Docker-Image-Tagging

Es gibt (Stand WP-039c) **keine** Registry, aus der `docker compose pull` ein fertiges Image
zöge — `backend` und `frontend` werden lokal aus dem Quellstand gebaut (ADR-0006). Ein
„Update über Docker" ist deshalb heute ein `git pull` plus `docker compose build`, nicht ein
Versionswechsel über Image-Tags. Das ist keine Lücke dieses Pakets, sondern der ehrliche Stand:
eine Registry-Veröffentlichung ist eine eigene Entscheidung (Namensraum, Signierung, wer
publizieren darf) und wartet auf F-002 (Lizenz) — ein Image öffentlich zu verteilen, bevor die
Lizenzfrage geklärt ist, wäre die falsche Reihenfolge.

## Konsequenzen

- Jede neue Migration bekommt eine `downgrade()`, die tatsächlich läuft. `upgrade head` prüft
  bereits jeder Testlauf automatisch (`tests/conftest.py` baut die Testdatenbank darüber auf);
  `downgrade` ist **nicht** Teil von `scripts/check.sh` — dieselbe Abwägung wie beim
  `esp32dev`-Build (ADR-0014): eine volle Kette bei jedem Gate zu fahren kostet Zeit, ohne bei
  unveränderten älteren Migrationen neue Information zu liefern. Der Nachweis für *diese*
  Kette ist ein Frischtest gegen eine Wegwerf-Datenbank (siehe oben) und wird bei künftigen
  Migrationen wiederholt, nicht automatisch erzwungen.
- `docs/DEVELOPMENT.md` nennt den Vier-Zeilen-Befehl wörtlich, damit niemand ihn aus
  Einzelteilen zusammensuchen muss.
- Sobald F-002 beantwortet ist und eine Registry existiert, ersetzt „Image-Tag ziehen" das
  lokale Bauen — dieses ADR bleibt gültig für die Frage *wann* migriert wird, nicht *woher*
  das Image kommt.
