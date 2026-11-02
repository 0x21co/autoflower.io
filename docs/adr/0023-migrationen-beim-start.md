# ADR-0023 — Migrationen laufen beim Start des Servers

**Status:** angenommen · 2026-09-02 · löst die Regel aus ADR-0006/Handbuch A.9 ab

## Kontext

Bis hierher galt: `alembic upgrade head` ist ein **Handgriff**. Die Begründung stand im
Handbuch und war gut — „damit sich das Datenbankschema nie unbeobachtet ändert".

An einem Tag hat diese Regel dreimal denselben Zustand erzeugt:

1. Merge von WP-082…091 → Spalte `device.role` fehlt → **jede** Anfrage 500.
2. Merge des Review-Zweigs → `cost.amount` als `numeric` erwartet → wieder 500.
3. Dazwischen ein Neustart, der nichts half.

Der Ablauf ist immer derselbe: neuer Code im Arbeitsverzeichnis, altes Schema in der
Datenbank. Der Hub fragt beim Start die Geräte ab, die Spalte fehlt, `lifespan` bricht ab —
und ein FastAPI ohne Startup beantwortet **jeden** Aufruf mit 500. Ein Neustart heilt es
nicht, weil ein Neustart nichts migriert. Die Fehlermeldung steht im Containerlog und
nirgends sonst; in der Oberfläche steht „500".

**Die Regel schützte niemanden.** Sie setzte voraus, dass zwischen Code und Start ein
Mensch steht, der weiss, dass es Migrationen gibt. Der Betreiber dieser Anlage baut sie
nicht, er benutzt sie — für ihn war die Regel kein Beobachtungspunkt, sondern eine
Fehlerquelle mit drei Anläufen.

## Entscheidung

`docker/backend-entrypoint.sh` führt `alembic upgrade head` aus, **bevor** der Server
startet, und gibt danach an den CMD ab.

* **Nur beim Serverstart.** Das Skript entscheidet am ersten Argument: `uvicorn` migriert,
  alles andere nicht. `scripts/check.sh` startet Container mit `ruff`, `mypy`, `pytest` und
  `--no-deps`, also ohne Datenbank — dort wäre eine Migration ein Fehler, kein Schutz.
* **In `base`, nicht im dev-Target.** Eine Anlage, die nur im Entwicklungsbau migriert,
  hätte den Fehler verschoben statt behoben.
* **Migrationen sind weiterhin in einer Transaktion** (`Will assume transactional DDL`).
  Eine fehlgeschlagene Migration lässt das Schema unverändert und den Container nicht
  starten — das ist die richtige Reihenfolge: lieber ein Container, der nicht hochkommt und
  es im Log sagt, als einer, der läuft und auf jede Anfrage 500 antwortet.

## Konsequenzen

**Gut:** `docker compose up -d` und `restart` genügen. Ein Update kann das Schema nicht
mehr hinter sich lassen. Verifiziert, nicht behauptet: Schema absichtlich um eine Revision
zurückgedreht, nur `restart` — die Anlage zog sich selbst auf `head` und antwortete mit 200.

**Preis:** Das Schema ändert sich jetzt tatsächlich beim Start, ohne dass jemand zusieht.
Wer ein Backup davor will, macht es davor — der Weg dazu steht im Handbuch (A.8), und die
Migration selbst ist rückwärts fahrbar (`alembic downgrade`).

**Was bleibt:** Ein Restore aus einem Backup fährt weiterhin von Hand, und das ist richtig —
ein Rückschritt in der Zeit ist keine Startroutine.
