# ADR-0012 — Die Anlage sichert sich selbst, ohne `pg_dump`

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §65, §64, §1

## Kontext

Spec §65 verlangt automatische Backups. Der Standardweg wäre `pg_dump` — und genau der ist
hier unbequem, aus drei Gründen, die alle gemessen und nicht vermutet sind.

**Erstens die Grösse.** `apt-get install --no-install-recommends postgresql-client` auf
`python:3.12-slim` kostet **85 MB**. Auf einer Box in Raspberry-Pi-Klasse (ADR-0001) ist das
dieselbe Art Entscheidung wie ffmpeg in ADR-0010 — nur dass ein Backup nicht optional sein
darf.

**Zweitens die Version.** Debian trixie liefert `pg_dump` **17.11**, der Server im Stack ist
**16.6**. Das funktioniert (ein neuerer Dump-Client kann ältere Server lesen), aber es ist
eine Kopplung, die niemand pflegt: die Distribution entscheidet, welche Client-Version im
Image landet, und ein Backup ist der letzte Ort, an dem man eine unbeobachtete Kopplung
haben will.

**Drittens: `pg_dump` liegt schon da, nur an der falschen Stelle.** Der Datenbank-Container
bringt `pg_dump 16.6` mit — genau passend. Erreichbar wäre er für das Backend nur über den
Docker-Socket, und den einem Anwendungscontainer zu geben heisst, ihm die Kontrolle über den
Host zu geben. Das ist kein Handel für ein Backup.

Vier Möglichkeiten:

**A — `postgresql-client` ins Backend-Image.** 85 MB, Versionskopplung, aber der Standardweg.

**B — Backup als Host-Skript** über `docker compose exec db pg_dump`. Kostet nichts und ist
robust — aber die Plattform sichert sich dann **nicht selbst**. Ein Backup, das jemand
einrichten muss, ist auf einem Gerät ohne Betreuung kein Backup (§1: Local First, niemand
betreut ein zweites System).

**C — Ein eigener Backup-Container** mit `pg_dump`. Sauber getrennt, aber ein vierter Dienst
im Compose-Stack für eine Funktion, die selten läuft.

**D — Die Anlage sichert ihre Daten mit eigenen Mitteln:** Tabellen als NDJSON, Bilder als
Dateien, Schema aus den Migrationen.

## Entscheidung

**D**, mit B als dokumentierter Ergänzung.

1. **Das Schema kommt aus den Migrationen, nicht aus dem Backup.** Alembic ist die Wahrheit
   über die Struktur — inklusive Hypertables, Continuous Aggregates und Policies, die kein
   `INSERT` je wiederherstellen würde. Ein Restore heisst deshalb: leere Datenbank,
   `alembic upgrade head`, Daten laden. Das ist ein Schritt mehr und ein Risiko weniger.
2. **Die Tabellenliste kommt aus `Base.metadata.sorted_tables`**, nicht aus einer Aufzählung.
   Damit ist jede neue Tabelle automatisch im Backup, und die Reihenfolge stimmt (topologisch
   nach Fremdschlüsseln). Eine handgeschriebene Liste hätte irgendwann eine Tabelle
   vergessen — und man merkt es beim Restore.
3. **Ein Backup umfasst zwei Dinge:** die Daten **und** das Medien-Volume (ADR-0009). Wer nur
   die Datenbank sichert, stellt einen Grow mit lauter kaputten Bildern wieder her. Genau
   dieser Fall ist während WP-028a einmal eingetreten.
4. **Ein Backup gilt erst als Backup, wenn es zurückgespielt wurde.** Die Prüfung macht das:
   in eine Wegwerf-Datenbank migrieren, laden, Zeilen vergleichen, Bilder auf Waisen prüfen.
   Ohne diesen Schritt ist ein Backup eine Vermutung.

### Der Preis, und warum er tragbar ist

Ein logisches Backup ist **grösser und langsamer** als ein `pg_dump -Fc` und nicht
byte-identisch. Dafür ist es in fünf Jahren mit jedem Werkzeug lesbar — dieselbe Haltung wie
in §64 („keine Vendor-Lock-in-Datenbank"), nur konsequent bis ins Backup. Und es hat einen
Nebeneffekt, den `pg_dump` nicht hat: man kann hineinsehen.

Was es **nicht** ersetzt: ein Point-in-Time-Recovery über WAL-Archivierung. Wer das braucht,
betreibt PostgreSQL bewusst und nimmt `pg_dump`/`pg_basebackup` — der Weg steht in
`docs/DEVELOPMENT.md` und ist mit Weg B in zwei Zeilen erledigt.

## Folgen

- Kein zusätzliches Paket im Image, keine Versionskopplung, kein Docker-Socket.
- Der Restore braucht **immer** eine migrierte Datenbank. Das steht in der Anleitung an
  erster Stelle, denn es ist der Schritt, den man vergisst.
- Continuous Aggregates sind nach einem Restore leer und füllen sich über die
  Refresh-Policy. Lesend fällt das nicht auf, weil sie seit WP-045 in Echtzeit über die
  Rohdaten hinweglesen — ein Grund mehr für diese Einstellung.
- Eine neue Tabelle ist automatisch im Backup. Ein Test prüft, dass jede Tabelle aus
  `Base.metadata` erfasst wird.
