# Entwicklung

Alles laeuft im Container — auf dem Host wird kein Python vorausgesetzt (ADR-0006).
Voraussetzung ist nur Docker.

## Starten

```bash
docker compose -f docker/docker-compose.yml up
```

Ohne weitere Konfiguration startet das Backend im **Simulationsmodus**: keine
Hardware noetig (Spec §49).

| Adresse | Inhalt |
|---------|--------|
| http://localhost:8000/health | Systemzustand |
| http://localhost:8000/docs | OpenAPI-Oberflaeche |
| http://localhost:8000/openapi.json | OpenAPI-Schema |
| localhost:1883 | MQTT (Mosquitto) |
| localhost:5432 | PostgreSQL + TimescaleDB |

Eigene Werte in `.env` setzen — Vorlage ist `.env.example`. Die echte `.env` ist per
`.gitignore` ausgeschlossen: im Repository liegen keine Passwoerter (Spec §58).

## Speicherplatz (Entwicklungs-Host)

Die Root-Platte ist nur 12 GB gross, `/home` hat ~80 GB. Docker liegt deshalb auf
**`/home/docker-data`** (`/etc/docker/daemon.json`: `"data-root"`). Nicht zurueck auf `/`
verschieben; bei Platzproblemen zuerst `docker builder prune -a` und `docker image prune -a`.

## Qualitaetsgate

```bash
scripts/check.sh
```

Fuehrt `ruff check`, `ruff format --check`, `mypy`, `pytest`, die Pruefungen der
Oberflaeche und die nativen Firmware-Tests im Container aus. Muss vor jedem Commit gruen
sein.

**Teilbereiche** — und zwar wirklich nur der genannte Teil (WP-141):

| Aufruf | Was laeuft |
|--------|------------|
| `scripts/check.sh` | alles |
| `scripts/check.sh fast` | alles ausser `pytest` — braucht keine Datenbank, ~3 Minuten |
| `scripts/check.sh lint` | `ruff check`, `ruff format --check` |
| `scripts/check.sh types` | `mypy` |
| `scripts/check.sh test` | `pytest` |
| `scripts/check.sh frontend` | Typecheck, ESLint, Prettier |
| `scripts/check.sh firmware` | native Firmware-Tests |

**Der Testlauf verteilt sich auf mehrere Prozesse** (`pytest-xdist`), und jede Testreihe
baut sich dabei ihre eigene Datenbank `motherplant_test_gw<N>`. `CHECK_JOBS` steuert das:
Vorgabe: **alle Kerne** (`nproc`), `CHECK_JOBS=0` schaltet die Verteilung ab (hilfreich, wenn ein Fehler nur
sporadisch auftritt), `CHECK_JOBS=auto` nimmt alle Kerne.

**Zwei Laeufe gleichzeitig gehen nicht** — eine Sperre (`/tmp/motherplant-check.lock`)
verhindert es. Ohne sie baut der zweite Lauf die Testdatenbank neu auf, waehrend der erste
darin arbeitet; die Fehler sehen dann aus wie Fehler im Code und sind keine.

## Datenbank

Das Schema wandert beim **Start des Backend-Containers** auf `head` (ADR-0023,
`docker/backend-entrypoint.sh`). Von Hand nötig ist nur, was Inhalt ist:

```bash
docker compose -f docker/docker-compose.yml exec backend python -m core.seed
```

Von Hand migrieren geht weiterhin — für einen gezielten Schritt oder zum Zurückfahren:

```bash
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
docker compose -f docker/docker-compose.yml exec backend alembic downgrade -1
```

Der Seed legt die mitgelieferten Sensor-Typen und einen Beispiel-Grow an (zwei
bestueckte Zonen, vier Geraete, fuenf Phasen mit Zielwerten). Er ist idempotent.

### Plattform-Update (WP-039c, ADR-0015)

```bash
git pull
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

Die Migration läuft im Start des Containers mit (ADR-0023).

**Migrationen laufen nie von selbst beim Start** (`SchemaMissingError` in
`backend/api/main.py`) — die letzte Zeile ist deshalb kein optionaler Schritt. Ohne sie
startet das Backend zwar, aber jeder Aufruf, der die neuen Tabellen/Spalten braucht, scheitert
mit einer Meldung, die genau diesen Befehl nennt.

**Downgrade:**

```bash
docker compose -f docker/docker-compose.yml exec backend alembic downgrade <vorherige-revision>
git checkout <vorheriger-commit>
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

Welche Revision „vorherig" ist, zeigt `git log -- backend/migrations/versions/` oder der
Kommentarkopf der jeweiligen Migrationsdatei (`Revises: …`). **Ein Downgrade verwirft Daten,
die unter dem neueren Schema entstanden sind** — er macht eine Software-Änderung rückgängig,
keine Zeitreise für Daten. Gemessen, nicht angenommen: die komplette Kette aller Migrationen
läuft in einer isolierten Wegwerf-Datenbank vollständig durch (`upgrade head`, `downgrade
base`, erneut `upgrade head`), siehe ADR-0015.

Es gibt derzeit **keine Registry** — `backend`/`frontend` werden lokal aus dem Quellstand
gebaut (ADR-0006), kein `docker compose pull`. Ein Update ist deshalb ein Quellstand-Wechsel
(`git pull`/`git checkout`), kein Image-Tag-Wechsel.

### Backup verschlüsseln (WP-037c1)

Zwei Betriebsarten, für zwei verschiedene Gefahren — **eine davon, nicht beide**:

```bash
# A) Öffentlicher Schlüssel: der private liegt woanders.
#    Schlüssel einmal in den Container-Schlüsselbund bringen — GNUPGHOME zeigt seit
#    diesem Fund auf /backups/.gnupg (ein Volume), nicht auf das Containerheim, sonst
#    verschwindet der importierte Schlüssel beim naechsten `instance.sh aktualisieren`:
docker compose -f docker/docker-compose.yml exec -T backend \
  gpg --import < backup-public.asc
# in der .env:
MOTHERPLANT_BACKUP_GPG_RECIPIENT=backup@example.com

# B) Passphrase: die Anlage kann ihre Backups selbst prüfen.
MOTHERPLANT_BACKUP_GPG_PASSPHRASE=ein-langes-passwort
```

Danach läuft `scripts/backup.sh` in der Reihenfolge **schreiben → prüfen → verschlüsseln**:
die Prüfung liest die Klartextdateien, und andersherum wäre sie wertlos. Am Ende bleiben zwei
Dateien:

```
20260828T040000Z.tar.gpg          das verschlüsselte Backup
20260828T040000Z.manifest.json    unverschlüsselt: Prüfsumme, Zeitpunkt, Zeilenzahl
```

Ein bestehendes Backup prüfen:

```bash
docker compose -f docker/docker-compose.yml exec backend \
  python scripts/backup_cli.py check-encrypted --target /backups/20260828T040000Z.tar.gpg
```

**Was diese Prüfung kann und was nicht** — das ist der Punkt, an dem Verschlüsselung
gefährlich wird, wenn man ihn übergeht:

| Fall | ohne Schlüssel | mit Passphrase |
|------|----------------|----------------|
| Datei beschädigt (halb kopiert, Bitfehler) | **erkannt** (Manifest) | erkannt |
| Tabelle im Inneren beschädigt | nicht erkannt | **erkannt** |
| Falscher oder verlorener Schlüssel | nicht erkannt | erkannt |

Im Empfänger-Betrieb sagt die Ausgabe darum ausdrücklich „kein Problem gefunden — aber **nicht**
vollständig geprüft" und nennt den Weg: den Restore **einmal** dort probieren, wo der private
Schlüssel liegt.

```bash
# auf der Maschine mit dem privaten Schlüssel:
gpg --decrypt 20260828T040000Z.tar.gpg | tar -x
```

Und `GET /health` schreibt bei jedem Aufruf dazu, wie gesichert wird — „es gibt ein Backup"
ohne diese Angabe lässt offen, ob dort Klartext liegt.

### Entferntes Backup-Ziel: S3 (WP-037c2, ADR-0016)

Optional (Local First, ADR-0001) — ohne `MOTHERPLANT_BACKUP_S3_BUCKET` ändert sich nichts.
Gesetzt, sind **Zugangsdaten und eine Kostenobergrenze Pflicht**; ohne sie startet die Anlage
mit einer Fehlermeldung, die genau die fehlende Variable nennt:

```bash
MOTHERPLANT_BACKUP_S3_BUCKET=meine-backups
MOTHERPLANT_BACKUP_S3_ACCESS_KEY=...
MOTHERPLANT_BACKUP_S3_SECRET_KEY=...
MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB=20
# Optional: eigener Endpunkt fuer MinIO/Backblaze/Hetzner statt AWS S3
# MOTHERPLANT_BACKUP_S3_ENDPOINT=https://minio.local:9000
```

**Nur verschlüsselte Backups werden hochgeladen** — ohne
`MOTHERPLANT_BACKUP_GPG_RECIPIENT`/`_PASSPHRASE` bleibt das Backup lokal, mit einer Zeile im
Protokoll, warum. Kein Schalter hebt das auf.

`GET /health` schreibt nach jedem Lauf dazu, was mit dem Ziel passiert ist — hochgeladen
(mit Grösse), übersprungen (Monatsobergrenze erreicht) oder fehlgeschlagen (mit Grund). Ein
Backup, das die Monatsobergrenze reisst, bleibt trotzdem lokal vorhanden.

Ein hochgeladenes Backup zurückholen:

```bash
docker compose -f docker/docker-compose.yml exec backend python scripts/backup_cli.py \
  fetch-s3 --key motherplant/2026-08/20260828T040000Z.tar.gpg --target /backups/wiederhergestellt.tar.gpg
docker compose -f docker/docker-compose.yml exec backend python scripts/backup_cli.py \
  check-encrypted --target /backups/wiederhergestellt.tar.gpg
```

**Nicht live gegen einen echten S3-kompatiblen Server geprüft** — nur gegen die
AWS-Dokumentation (Signatur, `tests/test_s3_signing.py`) und einen simulierten Transport
(Upload-/Obergrenzen-/Fehlerlogik, `tests/test_backup_remote.py`). Vor dem ersten echten
Einsatz lohnt sich ein Testlauf mit einem lokalen MinIO
(`docker run -p 9000:9000 minio/minio server /data`, `MOTHERPLANT_BACKUP_S3_ENDPOINT=http://localhost:9000`).

### Frischtest — läuft eine leere Installation noch?

Ein gewachsener Entwicklungsstand verbirgt, was eine frische Installation trifft: fehlende
Migrationen, doppelte Spalten, Startschritte in falscher Reihenfolge. Der Test kostet zehn
Minuten und lässt die eigenen Daten in Ruhe, weil er ein **eigenes** Compose-Projekt benutzt:

```bash
export POSTGRES_PORT=55432 MQTT_PORT=51883 MQTT_WS_PORT=59001 \
       BACKEND_PORT=58000 FRONTEND_PORT=53000
cd docker
docker compose -p motherplant-clean up -d db mqtt
docker compose -p motherplant-clean run --rm --no-deps --entrypoint sh backend \
  -c "alembic upgrade head && python -m core.seed"
docker compose -p motherplant-clean up -d backend
curl localhost:58000/api/v1/health

# Danach restlos entfernen — `-v` nimmt auch die Volumes mit:
docker compose -p motherplant-clean down -v
```

Neue Migration nach einer Modelaenderung:

```bash
docker compose -f docker/docker-compose.yml exec backend \
  alembic revision --autogenerate -m "beschreibung"
```

Danach die erzeugte Datei **lesen und pruefen**. Autogenerate erkennt keine
Timescale-Besonderheiten: Hypertables, Kompression und Retention werden von Hand
ergaenzt (siehe `migrations/versions/0001_initial_schema.py`). Benannte Enum-Typen
muessen im `downgrade()` explizit gedroppt werden, sonst scheitert ein erneutes
`upgrade` mit "type already exists".

Ein neues ORM-Modell muss in `core/registry.py` importiert werden — sonst fehlt es in
der Migration.

## Tests

Datenbank-Tests laufen gegen eine eigene Datenbank `motherplant_test`, die pro Testlauf
neu aufgebaut und per Alembic migriert wird. Damit sind auch Hypertables und Policies
getestet, nicht nur das ORM-Metadata.

```bash
docker compose -f docker/docker-compose.yml run --rm --no-deps backend pytest
docker compose -f docker/docker-compose.yml run --rm --no-deps backend pytest -k audit
```

## Oberfläche

```bash
docker compose -f docker/docker-compose.yml up frontend
open http://localhost:3000
```

Next.js 16 mit React 19, läuft im Container (ADR-0006). Abhängigkeiten werden beim
Start installiert, wenn `package-lock.json` neuer ist als `node_modules`.

Sieben Ansichten: Dashboard (Spec §23), Verlauf (§24), Timeline (§25), Geräte mit
Schaltmöglichkeit, Automation, Alerts, Protokoll.

Das Verlaufsdiagramm ist ein handgezeichnetes SVG ohne Bibliothek — die Begründung
steht in `frontend/components/Chart.tsx`. Es zeichnet `min`/`max` je Punkt als Band mit,
weil ein Mittelwert allein die Feuchtigkeitsspitze verschwinden lässt, und markiert
Schaltvorgänge aus dem Audit Log. Um es mit Daten zu sehen:

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off --ingest
# dann im Verlauf "ganzer Grow" wählen
``` Die Oberfläche **fragt ab** (2–10 s je Ansicht) und hört nicht auf einen
Socket: der Dashboard-Endpunkt liefert einen zusammenhängenden Zustand in einem Aufruf,
ein Socket müsste ihn aus Einzelmeldungen zusammensetzen.

Der API-Client in `frontend/lib/api.ts` ist handgeschrieben, nicht generiert — was
fehlt, fällt beim Typecheck auf. Zahlenformate stehen an einer Stelle
(`frontend/lib/format.ts`), damit eine Temperatur überall gleich aussieht.

```bash
cd frontend && npm run test    # Typecheck, Lint, Formatierung
scripts/check.sh               # prüft Backend und Oberfläche zusammen
```

## Einen Grow anlegen

Alles über die API, kein SQL nötig:

```bash
GROW=$(curl -s -X POST localhost:8000/api/v1/grows -H 'Content-Type: application/json' -d '{
  "name": "Testgrow", "plant_count": 4, "medium": "Erde",
  "zones": [{"key":"canopy","name":"Canopy"},{"key":"room","name":"Room"}],
  "phases": [
    {"name":"vegetative","ordinal":0,"planned_days":28,
     "targets":{"temperature":{"min":22,"target":25,"max":28},
                "humidity":{"min":55,"target":65,"max":72}}},
    {"name":"flowering","ordinal":1,"planned_days":56,
     "targets":{"temperature":{"min":22,"target":25,"max":28},
                "humidity":{"min":45,"target":55,"max":62}}}]}' | jq -r .id)

# Sensor anlegen, Messwert schicken, Dashboard ansehen
curl -X POST localhost:8000/api/v1/sensors -H 'Content-Type: application/json' \
  -d '{"name":"Canopy Temp","sensor_type_id":"temperature","grow_id":"'"$GROW"'"}'
curl "localhost:8000/api/v1/grows/$GROW/dashboard"
```

`GET /grows/{id}/dashboard` liefert die Ansicht aus Spec §23 in **einem** Aufruf:
Messwerte mit Zielabweichung, Kennzahlen, Gerätezustände, offene Alerts,
Sicherheitszustand. Eine Oberfläche, die das aus sechs Endpunkten zusammensetzt, zeigt
einen Zustand, den es nie gab.

Die erste Phase läuft nach dem Anlegen, die übrigen warten. Gewechselt wird über
`POST /grows/{id}/phases/activate` — das beendet die laufende Phase, startet die neue
und schreibt ein Ereignis in die Timeline (§25).

## Alerts

```bash
curl "localhost:8000/api/v1/alerts?grow_id=$GROW"                  # offene Alerts
curl "localhost:8000/api/v1/alerts?grow_id=$GROW&only_open=false"  # mit Historie
curl -X POST "localhost:8000/api/v1/alerts/evaluate?grow_id=$GROW" # sofort prüfen
curl -X POST "localhost:8000/api/v1/alerts/$ID/acknowledge"        # quittieren
```

Zwei Stufen, beide aus Zahlen, die ohnehin gesetzt sind: Zielbereich der Phase
verlassen ist `WARNING`, Sicherheitsgrenze überschritten ist `CRITICAL`.

Die **Mindestdauer** steht in `safety_limits.alerts` und ist wesentlich: ohne sie
alarmiert ein einzelner Ausreisser, und ein Alarm, der zu oft kommt, wird ignoriert.
Zum Ausprobieren lohnt es sich, sie kurz zu setzen:

```json
"alerts": {"critical_min_duration_s": 5, "min_duration_s": 10}
```

Ein Webhook wird über `safety_limits.alerts.webhook_url` gesetzt. Fällt er aus, bleibt
der lokale Alert bestehen, und `notified_channels` zeigt `failed: ...`.

## Schalten, Sicherheitsgrenzen, Audit Log

```bash
# Grenzen setzen (Spec §34, §35)
curl -X PUT "localhost:8000/api/v1/safety/$GROW" -H 'Content-Type: application/json' -d '{
  "max_temperature": 30.0,
  "max_device_output": 85.0,
  "device_ranges": {"exhaust-main": {"minimum": 20, "maximum": 75}},
  "emergency": {"hold_at_least": {"exhaust-main": 70, "circulation-main": 50}},
  "sensor_stale_timeout_s": 300}'

# Der einzige Weg zur Hardware. `reason` ist Pflicht.
curl -X POST localhost:8000/api/v1/devices/light-main/actuate \
  -H 'Content-Type: application/json' \
  -d '{"output": 100.0, "reason": "Test der Obergrenze"}'
#  → 200, verdict "clamp", applied 85.0  (Beispiel aus Spec §34)

# Fail-Safe auslösen
curl -X POST "localhost:8000/api/v1/safety/$GROW/fail-safe" \
  -H 'Content-Type: application/json' -d '{"reason":"Broker weg"}'

# Wer hat was warum getan — und was wurde verhindert?
curl "localhost:8000/api/v1/audit?grow_id=$GROW"
curl "localhost:8000/api/v1/audit?grow_id=$GROW&outcome=blocked"
```

**Autonomie-Level 0 blockiert jede Automation** (Spec §3: „Keine Steuerung") und ist
die Vorgabe für einen neuen Grow. Wenn eine Regel nichts tut, ist das die erste Stelle
zum Nachsehen — `GET /api/v1/safety/{grow}` zeigt den Level.

Eine Blockade antwortet mit **200**, nicht mit 4xx: sie ist ein Ergebnis, kein Fehler
des Aufrufers. Die Begründung steht in `constraint` und `detail`.

### Wiederholte Vorgänge sind ein Eintrag (WP-042)

Ein Regelkreis, der 100 % will, wo 85 % erlaubt sind, wünscht in **jedem** Zyklus
dasselbe. Vorher stand jeder Zyklus als eigene Zeile im Audit Log: gemessen 108
identische `CLAMPED`-Einträge in 20 Minuten, rund 7.800 am Tag für ein Gerät. Das
erfüllt Spec §56 dem Buchstaben nach und dem Sinn nach nicht — es begräbt die Einträge,
die etwas sagen.

Aufeinanderfolgende, in **Ergebnis, Zielwert, Akteur, Automation und
Blockierungsgrund** identische Vorgänge werden darum zu einem Eintrag zusammengefasst:

- `repeat_count` sagt, wie oft. `1` heisst einmal.
- `occurred_at` bleibt der Zeitpunkt der **ersten** — der Moment, in dem sich wirklich
  etwas geändert hat. Die Wirkungsmessung (§51) rechnet ab dort, und das ist richtig:
  die Wiederholungen haben nichts bewegt.
- `last_repeated_at` sagt, bis wann es so weiterging.
- `reason` ist die **erste** Begründung. Sie enthält bei Regler und Lichtplan die
  Uhrzeit bzw. den Messwert; sie zur Identität zu zählen würde die Zusammenfassung
  genau dort ausschalten, wo sie gebraucht wird.

Vorbild ist die Alert-Engine: „ein anhaltender Zustand ist **ein** Alert" — dieselbe
Trennung von Ereignis und Ausmass wie `Alert.raised_at` mit `duration_s`.

**Ein Fehler wird nie zusammengefasst.** Ein Treiber, der zehnmal nicht antwortet, ist
etwas anderes als einer, der einmal nicht antwortet — dort ist die Wiederholung die
Information.

### Digital Twin aus der Wirkung lernen (WP-025)

```bash
# Aktueller Zustand plus gelernte Wirkungen
curl "localhost:8000/api/v1/digital-twin/$GROW"

# Aus den bereits bewerteten Audit-Einträgen neu rechnen
curl -X POST "localhost:8000/api/v1/digital-twin/$GROW/learn"
```

Unter vier vergleichbaren Aktionen bleibt `models` leer. Das ist kein Fehler und keine
Nullwirkung, sondern „noch nicht gelernt". Jede Modellzeile nennt `samples`, Zeitfenster,
`uncertainty_per_output` und `method`. Der Hintergrundtask rechnet dieselbe Memory nach neuen
Wirkungsbewertungen automatisch neu; der POST ist der sichtbare manuelle Weg.

Adaptive Control gilt nur für PID-Vorschläge. Im Audit-Eintrag stehen dann
`digital_twin_model_id`, Samples, Erwartung, Unsicherheit und Mischanteil unter
`observations`. Das Ergebnis passiert danach dieselbe Safety Policy und dasselbe Gateway wie
ein statischer PID-Vorschlag (ADR-0004).

> **Mehrzieloptimierung (WP-026) ist auf ausdrücklichen Benutzerwunsch vollständig entfernt**
> (WP-108, 2026-09-27 in diesem Review nachgezogen): `backend/ai/optimization.py`,
> `backend/api/v1/optimization.py`, `frontend/app/optimization/` und die Tabelle
> `optimization_profile` existieren nicht mehr. Dieser Abschnitt beschrieb sie zuvor als
> aktuelles Feature.

## Automationen

```bash
# Regel anlegen (Beispiel aus Spec §18)
curl -X POST localhost:8000/api/v1/automations -H 'Content-Type: application/json' -d '{
  "grow_id": "'"$GROW"'",
  "rule": {
    "name": "humidity-control",
    "trigger": {"key": "humidity", "threshold": {"above": 62}},
    "conditions": {"phase": "flowering"},
    "action": {"device": "exhaust-main", "output": 70},
    "cooldown_s": 300, "priority": "high"}}'

# Probelauf: was würde jetzt passieren, und warum nicht?
curl -X POST "localhost:8000/api/v1/automations/evaluate?grow_id=$GROW"
```

Der Probelauf liefert **auch die nicht angewandten Regeln mit Grund** — `cooldown`,
`condition_not_met`, `no_value`, `device_unusable`, `lost_conflict`. „Warum passiert
nichts" soll ohne Logsuche beantwortbar sein.

**Hysterese ist für schaltende Regeln Pflicht** (Spec §19). Eine Regel mit
`action.power` und einer einzigen Schwelle wird mit 422 abgelehnt, ebenso ein Band
unter 1,0 Einheiten Abstand. Stetige Regeln (`output`, `delta`) brauchen keine.

Es gibt **keinen** Endpunkt, der eine Regel ausführt: die Engine erzeugt Vorschläge,
ausgeführt werden sie vom Actuation Gateway (ADR-0004, WP-012).

### Stetige Regelung (PID, Spec §20)

```bash
curl -X POST localhost:8000/api/v1/automations -H 'Content-Type: application/json' -d '{
  "grow_id": "'"$GROW"'",
  "rule": {
    "name": "temperatur-pid",
    "trigger": {"key": "temperature", "zone": "canopy", "continuous": true},
    "action": {"device": "exhaust-main", "pid": {
      "direction": "inverse", "kp": 20, "ki": 0.05, "kd": 5, "sample_interval_s": 60}},
    "cooldown_s": 0}}'
```

Vier Dinge, die das Schema erzwingt und die man sonst falsch macht:

- **`direction` hat keinen Standardwert.** Bei einer Abluft senkt mehr Ausgang die
  Temperatur (`inverse`), bei einer Heizung hebt er sie (`direct`). Aus dem Gerätetyp
  raten wäre falsch — derselbe Ventilator kühlt oder nicht, je nach Aufbau.
- **`continuous: true` statt einer Schwelle.** Hinter einem `threshold` würde der
  Regler genau dann abschalten, wenn er die Abweichung gerade abbaut.
- **`cooldown_s: 0`.** Der Regler hat mit `sample_interval_s` seine eigene
  Zeitschranke; zwei übereinander machen die wirksame unlesbar.
- **Kein Zielwert in der Regel.** Er kommt aus der laufenden Phase (Spec §12). Nennt
  die Phase für diese Größe keinen, meldet der Probelauf `no_target` statt zu raten.

Der Reglerzustand (Integrator, letzter Messwert, verstrichene Zeit) steht in
`automation.controller_state` und überlebt einen Neustart — ohne ihn springt der
Ausgang nach jedem Deployment. Eine **Probeauswertung schreibt ihn nicht**: wer eine
Regel durchrechnet, soll den laufenden Betrieb nicht verstellen.

Der Integrator hält an, wenn der Ausgang an der Grenze steht **oder das Gerät dem
Befehl nicht folgt** — begrenzt durch die Safety Policy, blockiert bei Autonomie-Level
0, oder defekt. Ohne das Zweite lädt er sich auf, während nichts ankommt, und beim
Anheben des Levels springt der Ausgang.

Im Simulator lässt sich das gegenrechnen (Spec §42):

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py temperature_pid --compare temperature_threshold
```

Beide Szenarien unterscheiden sich nur im `setpoint` der Abluft. Ergebnis: mittlere
Abweichung vom Ziel 0,022 K gegen 0,394 K, grösste Abweichung 0,78 K gegen 1,52 K, bei
etwas weniger Energie.

### Lichtplan pro Phase (Spec §12)

Der Plan gehört zur **Phase**, nicht zum Gerät: „18 Stunden Licht" ist eine Eigenschaft
des Wachstumsabschnitts. Welches Gerät ihm folgt, sagt eine Automation.

```bash
# Plan an der Phase setzen
curl -X PATCH "localhost:8000/api/v1/grows/$GROW/phases/$PHASE" \
  -H 'Content-Type: application/json' \
  -d '{"light_schedule": {"on": "06:00", "off": "00:00", "ramp_min": 20}}'

# Ein Gerät dem Plan folgen lassen
curl -X POST localhost:8000/api/v1/automations -H 'Content-Type: application/json' -d '{
  "grow_id": "'"$GROW"'",
  "rule": {
    "name": "lichtplan",
    "trigger": {"source": "clock", "continuous": true},
    "action": {"device": "light-main", "light": {}},
    "cooldown_s": 0}}'
```

Die Rampe liegt **innerhalb** des Fensters: um `on` beginnt sie bei 0 und erreicht nach
`ramp_min` den vollen Ausgang, vor `off` fällt sie so, dass sie **bei** `off` 0
erreicht. „An 06:00, aus 00:00" heisst also genau das. `ramp_min: 0` schaltet hart.

`light.maximum` begrenzt den Ausgang eines Geräts, ohne den Plan zu ändern — für zwei
Lampen unterschiedlicher Grösse an einem Plan.

Zwei Dinge, die das Schema erzwingt: `source: clock` gehört ausschliesslich zu einer
Lichtplan-Aktion und umgekehrt, und `cooldown_s: 0` ist Pflicht — ein Cooldown würde
die Rampe in Stufen zerlegen.

Ein Lichtplan ist von der **Blindflug-Sperre ausgenommen** (`sensor_stale_timeout_s`,
Spec §35): er hängt an der Uhr, nicht an einem Sensor. Ihn zu blocken, weil ein
Temperaturfühler schweigt, würde die Pflanze ins Dunkel stellen. Alle anderen Grenzen —
Ausgangsgrenzen, Mindestschaltzeit, Notfall-Halten, Autonomie-Level — gelten
unverändert; im Protokoll steht dann `clamped` mit der Grenze, die gegriffen hat.

Im Simulator gegenrechnen (Spec §42):

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py light_ramp --compare light_hard_switch
```

Beide Szenarien unterscheiden sich nur in `ramp_minutes`; die Abluft läuft in beiden als
PID-Regler auf 25 °C. Bewertet wird die Stunde um Lights-On. Ergebnis: **die Rampe
drittelt die grösste Abweichung** (0,56 K gegen 1,81 K), am **Mittel ändert sie
praktisch nichts** (0,252 gegen 0,264 K). Das ist der ehrliche Befund — eine Rampe
verteilt einen Sprung, sie verbessert nicht die Regelung im eingeschwungenen Zustand.

## Echtzeit (WebSocket)

```bash
# Mithören (im Container, websockets ist dort installiert)
docker compose -f docker/docker-compose.yml exec backend python - <<'EOF'
import asyncio, json, websockets
async def main():
    url = "ws://localhost:8000/api/v1/ws?grow_id=<GROW>"
    async with websockets.connect(url) as ws:
        while True:
            print(json.loads(await ws.recv()))
asyncio.run(main())
EOF
```

**Über den Socket gehen Benachrichtigungen, kein Zustand** — die Entscheidung und ihre
Begründung stehen in [ADR-0007](adr/0007-realtime-notifications.md). Der Zustand kommt
weiterhin aus `GET /grows/{id}/dashboard`; der Socket sagt nur, dass es etwas Neues gibt.
Wer den Dashboard-Zustand durch den Socket schicken will, baut ihn zum zweiten Mal, und
die zweite Fassung veraltet still.

Nachrichtentypen: `hello`, `ping`, `overflow`, `measurement`,
`measurement_implausible`, `sensor_stale`, `device_state`, `device_health`, `action`,
`alert`, `alert_resolved`. Die `hello`-Nachricht zählt sie selbst auf — ein Client muss
dafür nicht die Quellen lesen.

Der Endpunkt ist **Abnehmer** des internen Event-Busses (`EventBus.subscribe_all`), nie
ein zweiter Erzeuger. Ein neues Ereignis wird auf dem Bus veröffentlicht; hier ist dann
höchstens die Tabelle `TRANSLATIONS` zu ergänzen. Dabei gilt: **die Feldnamen werden
geprüft** (`unknown_fields()` plus Test), weil ein Tippfehler sonst still eine leere
Nachricht ergibt — genau das ist beim Bauen passiert.

Zwei Grenzen, die man kennen muss:

- **`measurement` ist nicht nach Grow gefiltert.** Ein Ingest-Stapel kann Sensoren
  mehrerer Grows enthalten, darum trägt das Ereignis keinen Grow. Ein Client für Grow A
  wird also auch von Grow B geweckt. Auf einer Box mit einem oder zwei Grows ist das
  belanglos; das Zusammenfassen auf Client-Seite ist ohnehin nötig (WP-016b).
- **Ein langsamer Client verliert Nachrichten, statt den Bus zu bremsen.** Die
  Warteschlange hält 200 Meldungen; danach fallen die ältesten weg und der Client
  bekommt ein `overflow` mit der Zahl. Richtige Reaktion darauf: alles neu laden.

### In der Oberfläche

`useLiveData` in `frontend/lib/hooks.ts` verbindet beides: eine Benachrichtigung löst ein
sofortiges Nachladen aus, die Abfrage bleibt als Rückfall und läuft langsamer, solange
der Socket steht. Es gibt darum **keinen** Ort, an dem die Oberfläche Zustand aus
Ereignissen zusammensetzt — das war die Bedingung aus ADR-0007.

```ts
const { data, error, live, lastEventAt } = useLiveData(
  () => api.dashboard(growId),
  growId,                       // `null` = noch kein Grow, ALL_GROWS = alle
  { fastMs: 3_000, slowMs: 20_000 },
);
```

Gemessen am laufenden Stack: von `mosquitto_pub` bis zum neuen Wert im DOM **959 ms** —
darin enthalten sind MQTT, Ingest, Event, Socket, das Bündelungsfenster, das Nachladen
und das Zeichnen. Vorher waren es bis zu 3 s (im Mittel 1,5). Der eigentliche Gewinn ist
aber nicht die Latenz, sondern **beides zugleich**: schneller *und* ein Siebtel der
Abfragen (20 s statt 3 s Abstand).

Drei Dinge, die dabei zu beachten sind:

- **Bündelung ist Pflicht** (`COALESCE_MS = 250`). Ein Regelzyklus erzeugt Messwert,
  Schaltvorgang und Gerätezustand innerhalb von Millisekunden; ohne Bündelung lädt die
  Seite dreimal. `measurement` trägt zudem keinen Grow — ein Ingest-Stapel kann Sensoren
  mehrerer Grows enthalten.
- **`null` heisst „noch kein Grow", `ALL_GROWS` heisst „alle".** Beides zu vermischen
  hiesse, beim ersten Rendern kurz alles zu abonnieren und die Verbindung sofort wieder
  abzubauen — Chrome quittiert das mit „WebSocket is closed before the connection is
  established", und das abgebrochene Upgrade sieht im Netzwerkprotokoll wie ein Fehler
  aus.
- **`overflow` braucht keinen Sonderweg.** Weil der Socket keinen Zustand trägt, ist die
  Antwort auf jede Meldung dieselbe: neu laden. Das ist der Ertrag von ADR-0007.

Der Verbindungszustand steht in jeder Ansicht (`LiveBadge`). Eine Ansicht, die
stillschweigend alte Werte zeigt, ist schlimmer als eine, die „nicht verbunden" sagt —
bei einem Grow ist das kein Komfort. Bei Verbindungsverlust bleibt der letzte Wert
stehen und die Abfrage läuft weiter; der Hinweis erklärt die Verzögerung, er warnt nicht
vor Datenverlust.

### Die Einrichtungsseite ist in Bereiche geteilt (WP-075)

`frontend/app/setup/page.tsx` zeigt **einen** von fünf Bereichen zur Zeit — Überblick,
Grow, Hardware, Sicherheit, System (`BEREICHE`). Vorher standen alle Karten gleichzeitig
im `.grid` (`repeat(auto-fit, minmax(300px, 1fr))`); Karten stark unterschiedlicher Höhe
landen darin in Spalten, die verschieden schnell enden. Jetzt liegt der Inhalt in
`.setup-col`, einer Spalte fester Breite (`max-width: 720px`). **Der freie Platz rechts
ist beabsichtigt** — er ist der Grund, warum die Seite ruhig wirkt, nicht ein Versehen.

Gruppiert ist nach **wann man etwas braucht**, nicht nach Datenmodell: Erstinbetriebnahme,
laufende Pflege und Verwaltung waren vorher gleichwertige Kacheln nebeneinander.

Vier Dinge, die beim Weiterbauen zu beachten sind:

- **Der gewählte Bereich liegt in `localStorage`** (`motherplant.setup.bereich`,
  `usePersistentState`), nicht in der Adresse — wie die Grow-Auswahl. Vorgabe ist der
  Überblick. Ein Bereich ist damit **nicht verlinkbar**; wer das ändert, muss beides
  umstellen, sonst gibt es zwei Wahrheiten.
- **Die Pflichtschritte stehen genau einmal**, in `pflichtSchritte(data)`. Sie speisen die
  Liste im Überblick *und* die Zahl am Reiter. Eine zweite Aufzählung für die Zahl würde
  als erste veralten.
- **Eine Karte, deren Voraussetzung fehlt, wird nicht ausgeblendet, sondern gesperrt** —
  `<Voraussetzung>` rendert stattdessen `.card.locked` mit Titel, Grund im Klartext und
  meist einem Knopf in den Bereich, wo sich die Voraussetzung erfüllen lässt.
  `ziel={null}` heisst: sie entsteht im selben Bereich, ein Sprung wäre sinnlos. **Nicht
  ausblenden** — WP-060 hat das Projekt schon einmal gekostet: wer die Karte nicht sieht,
  sucht eine Funktion, die scheinbar fehlt.
- **Ohne Grow gibt es keine Reiter.** Fünf Reiter, von denen vier leer sind, wären genau
  die Orientierungslosigkeit, gegen die das Paket antritt.

Kein Backend-Eingriff — alle Endpunkte sind unverändert.

### Sensoren und Geräte ändern

Sensoren, Geräte und Kameras haben je **eine** Karte im Bereich Hardware: oben die Liste
(WP-041a), darunter ein eingeklapptes `<details className="adder">` zum Anlegen. Vorher
waren das zwei Karten je Gerätetyp, und die Verwaltungskarte sagte meistens nur, dass sie
leer ist — drei leere Platzhalter direkt nach dem Anlegen eines Grows.

Ab `LISTE_GEDECKELT_AB = 8` Einträgen bekommt die Liste `.rows.capped`: feste Maximalhöhe,
eigener Scrollbereich, **sichtbarer Rahmen**. Der Rahmen ist nicht Zierde — ohne ihn sieht
eine abgeschnittene Liste aus wie eine vollständige.

Jede Zeile lässt sich aufklappen: Sensor mit Name, Zone, Node, Kalibrierung und
`stale_after_s`; Gerät mit Name, Zone und den Ausgangsgrenzen.

**Stilllegen steht vor Löschen** — nicht als zwei gleichwertige Knöpfe. Ein stillgelegter
Sensor liefert nichts mehr, ein stillgelegtes Gerät schaltet nicht mehr, und in beiden
Fällen bleibt die Historie. Das ist der normale Weg; Löschen ist der zweite Schritt.

Die **Rückfrage beim Löschen kommt vom Server**: er antwortet mit 409 und nennt die Zahl
(siehe „Löschen und Historie"). Die Oberfläche zeigt diese Meldung im Wortlaut und
erfindet keinen eigenen Warntext — die Zahl stimmt dann, und es gibt keine zweite
Wahrheit. Ein Löschen **ohne** Historie geht beim ersten Klick durch: wer sich vertippt
hat, soll nicht durch eine Rückfrage müssen, die nichts schützt.

Deshalb sind die 409-Meldungen so formuliert, dass sie **Handlungen** nennen und keine
HTTP-Aufrufe: dieselbe Zeichenkette erscheint im Terminal und neben einem Knopf, der
genau das tut.

Die **Grenzen im Geräteformular** sind die konfigurierten Grenzen des Geräts
(`min_output`/`max_output`, Spec §10) — nicht die Fähigkeiten des Treibers
(`capabilities`, §9) und nicht die Sicherheitsgrenzen des Grows (§34). Alle drei gelten,
und die kleinste gewinnt; `effective_*` ist der Schnitt der ersten beiden.

Die **Treiber-Konfiguration** lässt sich in der Oberfläche nicht ändern. Über die API
geht es (`PATCH /devices/{id}` lädt den Treiber neu — nachgemessen), aber die Felder
kommen aus dem `config_schema` und ein falscher Wert legt das Gerät still. Wer eine
andere Konfiguration braucht, legt ein neues Gerät an und legt das alte still.

## Grow-Profile (Spec §13)

Ein Profil ist ein **Rezept**, keine Anlagenbeschreibung. Spec §13 nennt „Indoor Soil,
60×60, 200 W LED" — das beschreibt, wie man einen Grow fahren will, nicht welche Geräte
in dieser Box hängen. Daraus folgt, was mitgeht:

| Im Profil | Nicht im Profil, und warum |
|---|---|
| Zonen (nach **Schlüssel**, nicht nach ID) | **Geräte** — sie haben Installations-IDs; dafür gibt es `GET/POST /devices/export\|import` |
| Phasen mit Zielbereichen und Lichtplan | **`device_ranges`, `emergency.hold_at_least`** — sie nennen Geräte-IDs |
| die geräteunabhängigen Sicherheitsgrenzen | **Automationen** — sie nennen Geräte; eine Zuordnung „Rolle → Gerät" ist ein eigenes Paket |

```bash
# Der wichtigste Weg: einen gelaufenen Grow festhalten
curl -X POST "localhost:8000/api/v1/profiles/from-grow/$GROW" \
  -H 'Content-Type: application/json' \
  -d '{"name": "Indoor Soil 60x60", "is_template": true}'

curl "localhost:8000/api/v1/profiles"
curl "localhost:8000/api/v1/profiles/$PROFILE/export" > rezept.yaml
curl -X POST "localhost:8000/api/v1/profiles/import?source=datei" \
  -H 'Content-Type: application/yaml' --data-binary @rezept.yaml

# Anwenden. Antwortet mit 200 und Bericht, auch wenn nichts gesetzt wurde.
curl -X POST "localhost:8000/api/v1/profiles/$PROFILE/apply/$GROW"
curl -X POST "localhost:8000/api/v1/profiles/$PROFILE/apply/$GROW?replace=true"
```

Drei Regeln, die aus dem Bestand kommen und nicht neu erfunden sind:

- **Ein Import überschreibt nicht, er versioniert.** `grow_profile` ist seit WP-003 auf
  `(name, version)` eindeutig — Profile waren von Anfang an versioniert gedacht. Zweimal
  derselbe Name ergibt Version 2.
- **Anwenden auf einen Grow mit Phasen wird abgelehnt**, ohne `replace`. Ein Profil
  darauf zu legen würde Zielbereiche im Betrieb austauschen.
- **Ein Profil greift ganz oder nicht.** Bei einem Problem wird zurückgerollt: eines, das
  zur Hälfte greift, ist schwerer zu reparieren als eines, das gar nicht greift.

Zonen werden **nie ersetzt** — Sensoren und Geräte hängen an der Zonen-ID. Die
Sicherheitsgrenzen werden **zusammengeführt**, nicht ersetzt: ein Profil kennt die
gerätebezogenen Grenzen dieser Anlage nicht und darf sie nicht wegnehmen.

### YAML 1.1 und Uhrzeiten

**`yaml.safe_dump` schreibt `18:00` unquotiert, und YAML 1.1 liest das als
Sexagesimalzahl 1080.** Betroffen ist jede Uhrzeit ab 10:00 — also gerade die üblichen
Lichtpläne („18/6"). Bei `06:00` passiert es nicht, weil das Muster eine führende Ziffer
1–9 verlangt; ein Round-Trip-Test mit `06:00` besteht darum aus Glück.

`grow/profiles.py` benutzt deshalb einen eigenen Dumper, dessen Regel die Frage selbst
ist: *lädt sich dieser Text unquotiert wieder als derselbe Text?* Wenn nicht, wird
quotiert. Eine Liste gefährlicher Muster (`yes`, `no`, `on`, Uhrzeiten, `007` …) wäre
immer unvollständig; diese Prüfung ist es nicht.

Dieselbe Falle hat das Projekt schon zweimal getroffen — bei den **Schlüsseln**
`on:`/`off:` in `simulation/scenario.py` und `automation/lighting.py`. Hier ging es um
die **Werte**.

## Löschen und Historie (Spec §41)

**Löschen nimmt die Historie mit.** Das steht hier, weil zwei Docstrings bis WP-043 das
Gegenteil behaupteten und der Unterschied Datenverlust ist:

| Was | Fällt mit | Warum |
|-----|-----------|-------|
| Sensor | seine Messwerte | `measurement.sensor_id ON DELETE CASCADE` |
| Grow | Zonen, Phasen, Ereignisse, Automationen, Sensoren **und deren Messwerte** | `sensor.grow_id` CASCADE, darüber `measurement` |
| Gerät | `device_output` — Energie- und Laufzeithistorie (§29, §51) | `device_output.device_id` CASCADE |
| Grow | seine **Bilder** — Zeile und Datei (§26) | `image.grow_id` CASCADE, Datei danach |
| — | **nie** das Audit Log | es hängt bewusst nicht per Fremdschlüssel am Grow (§56) |

Darum antworten alle drei Endpunkte mit **409**, wenn Historie vorhanden ist, nennen die
Zahl und den Weg, der sie behält:

```bash
curl -X DELETE "localhost:8000/api/v1/sensors/$SENSOR"
# → 409 "Sensor 'Canopy' hat Historie: 4 Messwerte. Löschen würde sie mitnehmen.
#         Zum Stilllegen ohne Datenverlust: PATCH mit {"enabled": false}."

curl -X DELETE "localhost:8000/api/v1/sensors/$SENSOR?force=true"   # → 204, Daten weg
```

Der normale Weg ist **stilllegen, nicht löschen**: `enabled: false` bei Sensor und
Gerät, `status: completed` oder `aborted` beim Grow. Das gab es schon — es war nur nicht
sichtbar, und Löschen war der bequemere Knopf.

**Warum nicht `ON DELETE SET NULL`,** damit Messwerte den Sensor überleben:
`measurement.sensor_id` ist `NOT NULL` und Teil des Hypertable-Schlüssels. Der Ingest
dedupliziert per `ON CONFLICT (time, sensor_id)`, und ein NULL kollidiert mit nichts —
die Deduplizierung wäre still kaputt. Ein NULL an dieser Stelle wäre ein zweiter Fehler,
um einen ersten zu verdecken.

Ein erzwungenes Löschen wird geloggt (`Loeschen mit Datenverlust erzwungen`). Es ist der
einzige Beleg, dass es passiert ist — danach fehlen die Zeilen.

## Sicherheit (Spec §58)

Was WP-038a leistet — und was ausdrücklich nicht.

### Node-Tokens

```bash
# Token erzeugen. Der Klartext kommt EINMAL zurück, gespeichert ist nur ein Hash.
# Mit eingeschalteter Anmeldepflicht braucht dieser Aufruf die Rolle `admin` (WP-078):
# ein Token auszustellen ist der Zugang zum Ingest-Pfad. Dann `-b cookies.txt` dazu.
curl -X POST localhost:8000/api/v1/nodes/node-01/token

# Einspeisen mit Token
curl -X POST localhost:8000/api/v1/measurements \
  -H 'Content-Type: application/json' \
  -H 'X-Node-Token: <token>' \
  -d '{"measurements":[{"sensor_id":"…","value":24.4,"unit":"celsius"}]}'

# Token entfernen (Node ausser Betrieb nehmen, ohne ihn zu löschen)
curl -X DELETE localhost:8000/api/v1/nodes/node-01/token
```

**Die Regel, und die Begründung steht in
[ADR-0008](adr/0008-node-tokens.md):** ein mitgeschicktes Token wird **immer** geprüft —
ein falsches ergibt 401, auch wenn keines verlangt ist. Ob eines **verlangt** wird,
entscheidet `MOTHERPLANT_REQUIRE_NODE_TOKEN` (Standard `false`), und zwar unabhängig vom
Betriebsmodus. Damit läuft derselbe Codepfad in der Simulation und im Ernstfall; eine
Prüfung, die nur dort läuft, wo sie nie getestet wird, ist keine.

`GET /health` weist `require_node_token` aus. Der gefährlichste Fall ist nicht eine
offene Anlage, sondern eine, die man für geschlossen hält.

### Anmeldung (WP-031a, ADR-0013)

```bash
# Erster Benutzer — geht ohne Anmeldung und wird immer `owner`.
# Eine frisch aufgesetzte Anlage hat niemanden, der ihn anlegen könnte, und ein
# Standardpasswort im Repository verbietet §58 ausdrücklich.
curl -X POST localhost:8000/api/v1/auth/users \
  -H 'content-type: application/json' \
  -d '{"name": "thomas", "password": "ein-langes-passwort"}'

# Anmelden — das Sitzungstoken kommt als HttpOnly-Cookie, nie im Antwortkörper.
curl -c cookies.txt -X POST localhost:8000/api/v1/auth/login \
  -H 'content-type: application/json' \
  -d '{"name": "thomas", "password": "ein-langes-passwort"}'

curl -b cookies.txt localhost:8000/api/v1/auth/me
curl -b cookies.txt -X POST localhost:8000/api/v1/auth/logout

# Ob eine Anmeldung verlangt ist (ohne Anmeldung abrufbar):
curl localhost:8000/api/v1/auth/status
```

**Die Anmeldepflicht ist vorgegeben aus** (`MOTHERPLANT_REQUIRE_AUTH=false`), aus demselben
Grund wie bei den Node-Tokens: §57 nennt sie „für Einzelbenutzer zunächst optional", und eine
erzwungene Anmeldung im Heimnetz endet mit einem Passwort auf einem Zettel am Zelt. **Ein
falsches Sitzungstoken wird trotzdem immer abgelehnt** — nie ein „dann eben ohne".

Mit Pflicht gilt die Grobregel aus der Middleware (`api/auth_guard.py`): lesen darf jeder
angemeldete Benutzer, schreiben ab `operator`, Benutzerverwaltung nur `owner`. Wo das zu grob
ist, steht es in `RULES` — Sicherheitsgrenzen und Einrichtung brauchen `admin`, der
Bedienpfad `devices/*/actuate` genügt sich mit `operator`.

**Die Muster sind Pfadsegmente, nicht Zeichenketten**, und `*` steht für genau ein Segment.
Ein Pfad, den die Tabelle nicht kennt — also alles ausserhalb von `/api/v1` — verlangt
`owner`. Warum die Prüfung so und nicht als Abhängigkeit an jedem Endpunkt hängt, und was
mit der vorherigen Fassung schiefging, steht in
[ADR-0022](adr/0022-berechtigungspruefung-an-pfadmustern.md).

**Der Node-Pfad behält seine eigene Prüfung** — ein Sensorknoten hat kein Cookie. Die
Ausnahme gilt für `POST /api/v1/measurements` und nur, wenn der Aufruf ein `X-Node-Token`
mitschickt; geprüft wird es vom Endpunkt (ADR-0008).

**Der WebSocket prüft selbst.** `BaseHTTPMiddleware` sieht keine WebSocket-Verbindungen — für
`/api/v1/ws` steht die Prüfung darum im Endpunkt, mit derselben Funktion. Wer einen weiteren
Nicht-HTTP-Zugang baut, muss dasselbe tun.

**Drei Regeln, die aus WP-078 kommen und beim Erweitern zählen** (die drei Befunde dahinter
stehen im Changelog):

1. **Ausnahmen tragen Methode *und* Pfad** (`OPEN_ENDPOINTS`), nie ein Präfix. Der einzige
   offene Eintrag ist `POST /api/v1/measurements` — der Ingest eines Nodes. `GET` auf
   denselben Präfix sind die Messdaten der Anlage und bleiben geschlossen; ein Präfix kann
   diese beiden Fragen nicht auseinanderhalten.
2. **Pfade mit einer Kennung in der Mitte gehören in `PATTERN_RULES`, nicht in `RULES`.**
   `RULES` vergleicht mit `startswith`; `/api/v1/devices/{id}/actuate` fängt nicht mit
   `/api/v1/devices/actuate` an. Eine Regel, die nie greift, sieht in der Tabelle richtig
   aus.
3. **Ohne `/api/v1`-Prefix liegt nur `/health`.** Die Rollentabelle prüft Präfixe *mit*
   `/api/v1`; jeder weitere Mountpunkt umgeht sie vollständig und fällt auf `operator`
   zurück. Wer eine zweite Adresse braucht, gibt ihr denselben Schutz.

Wer eine Regel ergänzt, prüft den Pfad **gegen die App** — `create_app().routes` — und nicht
aus dem Gedächtnis. Zwei Tests standen auf Adressen, die es nie gab, und waren grün.

**Passwörter:** PBKDF2-HMAC-SHA256 mit 600 000 Runden, aus der Standardbibliothek. Gemessen
57 ms im Container, auf einem Raspberry Pi 0,3–0,5 s. Die Rechnung läuft in einem
Arbeitsthread (`asyncio.to_thread`) — synchron im Anfragepfad stand währenddessen der ganze
Prozess still, Automationszyklus eingeschlossen. Warum nicht argon2, und was dieser Verzicht
kostet, steht in [ADR-0013](adr/0013-passwoerter-und-sitzungen.md).

**Fehlversuche** werden je Anmeldename gezählt (`auth.service.LoginThrottle`): fünf sind
frei, danach wächst die Antwortzeit um zwei Sekunden je Versuch, gedeckelt auf eine Minute.
Gewartet, nicht abgelehnt — eine eigene Meldung verriete, dass es den Namen gibt. Und keine
Sperre: eine Sperre bräuchte einen Weg zurück, und den gibt es hier nicht.

**Sitzungen** stehen in der Datenbank, nicht in einem JWT: „abmelden" muss bei einer Anlage,
die Lampen und Pumpen schaltet, sofort wirken. `POST /auth/logout-everywhere` beendet alle
Sitzungen eines Benutzers, ein Passwortwechsel ebenfalls.

Gespeichert ist nur der Hash des Tokens, und der ist **deterministisch** (`sha256d$…`) — das
Token hat 256 Bit Zufall, da gibt es nichts zu erraten, und ein gesalzener Hash wäre nicht
nachschlagbar. Für Passwörter gilt das ausdrücklich nicht; die Begründung steht im Nachtrag
zu [ADR-0013](adr/0013-passwoerter-und-sitzungen.md). Abgelaufene Sitzungen räumt eine
Hintergrundschleife alle sechs Stunden weg.

### MQTT absichern (WP-038b)

```bash
# In der .env:
MQTT_USERNAME=motherplant
MQTT_PASSWORD=ein-langes-passwort

docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt backend
```

Sobald `MQTT_PASSWORD` gesetzt ist, legt der Broker beim Start eine Passwortdatei an und
**lehnt anonyme Verbindungen ab**; der Hub meldet sich mit denselben Werten an, weil die
Compose-Datei beide an dieselbe Variable hängt. Prüfen:

```bash
# Ohne Zugangsdaten — erwartet: "Connection Refused: not authorised"
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_sub -h localhost -t 'test/#' -C 1 -W 3

# Mit Zugangsdaten — erwartet: kein Fehler
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -u motherplant -P ein-langes-passwort -t test/x -m hallo
```

`GET /health` schreibt dann, als wer der Hub sich anmeldet. **Das ist keine Aussage über den
Broker**: dass der Hub Zugangsdaten benutzt, heisst nicht, dass anonyme Verbindungen abgelehnt
werden — das steht in der Broker-Konfiguration.

### MQTT über TLS (WP-038c1)

Zugangsdaten **ohne** TLS gehen im Klartext über das Netz. In einem Heimnetz (ADR-0001) ist das
ein anderer Schutz als keiner — ein fremdes Gerät muss sie erst kennen —, aber es ist kein
Schutz gegen jemanden, der den Verkehr sieht. `GET /health` schreibt genau das in die
MQTT-Komponente, sobald Zugangsdaten ohne TLS benutzt werden.

Selbst signiert ist der vorgesehene Weg (Entscheidung F-007) — und zwar mit einer **eigenen
kleinen CA**, nicht mit einem einzelnen Zertifikat. Der Unterschied ist der Aufwand danach: ein
selbst signiertes Serverzertifikat muss auf jedem Gerät einzeln eingetragen werden, und wieder,
sobald es abläuft oder die Anlage eine neue Adresse bekommt. Mit einer CA wird einmal die CA
verteilt.

```bash
# 1. CA und Serverzertifikat erzeugen. Ist die Anlage unter einem festen Namen oder einer
#    festen IP erreichbar, gehört das dazu — ein Zertifikat gilt nur für die Namen, die
#    drinstehen.
HOSTS="growbox.local,192.168.1.50" scripts/certs.sh

# 2. certs/ca.crt auf die Nodes bringen. Erst danach weiter.

# 3. Broker neu starten: der TLS-Listener kommt dazu, sobald Zertifikate da liegen.
docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt

# 4. Prüfen — mit CA erwartet: kein Fehler; ohne CA erwartet: "Protocol error"
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -p 8883 --cafile /mosquitto/tls/ca.crt -t test/tls -m hallo

# 5. Den Hub umstellen. Der Wert ist der Port, damit Port und Zertifikat nicht
#    auseinanderlaufen können.
MQTT_TLS=8883 docker compose -f docker/docker-compose.yml up -d --force-recreate backend
```

`GET /health` schreibt danach `· TLS` in die MQTT-Komponente.

**Der Listener 8883 kommt neben 1883, nicht anstelle.** Das ist die wichtigste Zeile dieses
Abschnitts: ein Broker, der nur noch TLS annimmt, lässt jeden Node verstummen, der die CA noch
nicht kennt — und eine Anlage, deren Nodes schweigen, sieht aus wie eine kaputte Anlage, nicht
wie eine falsch konfigurierte. Wer 1883 schliessen will, entfernt die Portfreigabe in
`docker/docker-compose.yml`, und zwar erst, wenn alle Nodes umgestellt sind.

**Browser warnen.** Eine eigene CA kennt kein Browser. Solange nur MQTT über TLS läuft, betrifft
das niemanden; sobald die Oberfläche dazukommt (WP-038c2), muss `certs/ca.crt` in den
Zertifikatsspeicher des Rechners, oder die Warnung bleibt — und eine Warnung, die man jeden Tag
wegklickt, erzieht zum Wegklicken.

**Wenn die Adresse nicht im Zertifikat steht**, gibt es `MOTHERPLANT_MQTT_TLS_INSECURE=true`:
verschlüsselt bleibt es, ungeprüft ist, mit *welchem* Server. Der Hub protokolliert das bei
**jedem** Verbindungsaufbau, nicht nur beim ersten — der bequeme Schalter ist der, den man nach
dem Debuggen vergisst. Besser ist `HOSTS=` an `scripts/certs.sh`.

**Eine falsche Zertifikatsangabe schaltet nicht die Anlage ab.** Local First (§2) gilt hier
genauso wie für einen nicht erreichbaren Broker: der Hub startet ohne MQTT weiter, und der Grund
steht in `/health` statt in einem Reconnect-Loop.

Was TLS **nicht** ersetzt: Zugangsdaten. `require_certificate false` ist gesetzt — die Nodes
weisen sich mit Benutzer und Passwort aus (WP-038b), nicht mit einem Zertifikat pro Node. Ein
Client-Zertifikat je Node ist eine eigene Entscheidung, kein Nebeneffekt davon, dass hier
Dateien liegen.

### TLS für die Oberfläche (WP-038c2, ADR-0017)

Derselbe Weg wie bei MQTT: `scripts/certs.sh` erzeugt CA und Serverzertifikat (falls noch
nicht geschehen), ein `nginx`-Dienst terminiert TLS davor und leitet an `frontend:3000`
weiter — die Next-Rewrite dort bleibt der einzige Weg zum Backend.

```bash
HOSTS="growbox.local,192.168.1.50" scripts/certs.sh   # falls noch nicht gelaufen
docker compose -f docker/docker-compose.yml --profile tls up -d proxy
```

**Opt-in über ein Compose-Profil**, nicht Teil von `docker compose up`: ohne Zertifikate hat
der Dienst keinen sinnvollen Betrieb, und `entrypoint.sh` bricht dann mit einer klaren Meldung
ab, statt in einer Neustartschleife zu hängen.

```bash
curl --cacert certs/ca.crt https://localhost/api/v1/health
```

**Browser kennen die eigene CA nicht** — `certs/ca.crt` gehört in den Zertifikatsspeicher des
Rechners, sonst bleibt die Warnung (dieselbe Lage wie bei MQTT-TLS).

Gemessen, nicht angenommen: eine echte WebSocket-Verbindung zu `wss://.../api/v1/ws` über den
Proxy liefert die `hello`-Nachricht der Realtime-Schicht (WP-016a/b) — ohne den
`map $http_upgrade $connection_upgrade`-Kniff in `docker/nginx/nginx.conf` wäre das lautlos
ausgeblieben, ohne dass ein Fehler es gesagt hätte.

Portfreigabe: `PROXY_TLS_PORT` (Vorgabe 443). `frontend:3000` bleibt daneben unverschlüsselt
erreichbar — dieselbe Haltung wie 1883 neben 8883 bei MQTT-TLS.

### Secrets im Log

Die Redaktion sitzt im **Formatter** — der einzigen Stelle, durch die jede Logzeile
geht. `safe_extra()` gibt es weiterhin, aber es wird zweimal benutzt und `extra=`
hundertmal; eine Schutzmassnahme, an die man sich erinnern muss, ist keine.

Redigiert wird:

- **Namen, die ein sensibles Wort enthalten** — nicht nur exakte Treffer. `node_token`,
  `mqtt_password`, `access_token` gingen vorher durch. Ein generisches `key` steht
  absichtlich **nicht** in der Liste: es käme in `zone_key`, `external_key` und
  `grow_key` vor und würde die Fehlersuche behindern, ohne etwas zu schützen.
- **verschachtelt und in Listen** — eine Geräteliste mit Treiberkonfigurationen ist
  genau die Form, in der Zugangsdaten auftauchen.
- **URLs mit Pfad in freiem Text.** Bei einem Slack- oder Discord-Webhook **ist der Pfad
  das Geheimnis**, und `httpx` schreibt die volle URL in die Fehlermeldung. Schema und
  Host bleiben stehen: „welcher Kanal hat nicht geklappt" ist die Information, die man
  braucht.

Der konkrete Anlass war ein echter Leck-Pfad: eine fehlgeschlagene Webhook-Zustellung
speicherte `str(error)` in `alert.notified_channels` — also in die **Datenbank** und in
`GET /alerts`.

### Secrets im Repo

`.env` ist in `.gitignore` (`.env.*` mit Ausnahme `.env.example`). Im Repo liegt nur
`.env.example` mit Erklärungen, nie mit Werten.

## Bilder (Spec §26)

Ein Bild gehört zu einem Grow und kann zu einem **Ereignis** gehören — dann erscheint es
in der Timeline neben der Notiz, zu der es aufgenommen wurde.

```bash
# Ablegen (multipart). Der Dateiname wird NICHT zum Pfad, nur zur Beschriftung.
curl -X POST http://localhost:8000/api/v1/images \
  -F "grow_id=$GROW" -F "event_id=$EVENT" -F "caption=Canopy von oben" \
  -F "file=@canopy.jpg"

curl "http://localhost:8000/api/v1/images?grow_id=$GROW&kind=reference"
curl "http://localhost:8000/api/v1/images/$IMAGE/file" -o bild.jpg
curl http://localhost:8000/api/v1/images/orphans
curl -X DELETE "http://localhost:8000/api/v1/images/$IMAGE"
```

In der Oberfläche hängt das Formular an der Timeline: eine Notiz nimmt ein Bild mit.

### Kameras (WP-028b)

```bash
curl http://localhost:8000/api/v1/cameras/drivers      # was es gibt, samt Ladefehlern
curl -X POST http://localhost:8000/api/v1/cameras -H 'Content-Type: application/json' \
  -d '{"id":"cam-canopy","name":"Canopy oben","grow_id":"'$GROW'",
       "interval_minutes":10,"reference_hour":12}'

curl -X POST http://localhost:8000/api/v1/cameras/cam-canopy/capture     # manuell (§26)
curl -X POST "http://localhost:8000/api/v1/cameras/cam-canopy/capture?kind=reference"
curl -X DELETE "http://localhost:8000/api/v1/cameras/cam-canopy/schedule?reference=false"
```

**Eine Kamera ist eine Quelle, kein Aktor.** Darum eine eigene Tabelle, ein eigener
Treibervertrag (`media/camera.py`) und ein eigenes Register — und kein Weg durch das
Actuation Gateway (ADR-0004). Eine Kamera hat nichts zu schalten; sie dort einzuhängen
hiesse, den sicherheitskritischsten Pfad des Projekts mit Aufrufen ohne Wirkung auf die
Anlage zu belasten, und das Audit Log (§56) bekäme Zeilen für Aufnahmen.

Kameratreiber liegen trotzdem in `drivers/` — dort steht **aller** gerätespezifische Code
(ADR-0003). Ein Modul meldet sich als `PLUGIN` (Gerät) **oder** als `CAMERA` (Kamera) an;
beide Register überspringen, was ihnen nicht gehört.

Der **Zeitplan**: `interval_minutes` („Capture every 10 minutes") und `reference_hour`
(„Daily reference 12:00", **Ortszeit**). Beide sind optional und standardmässig aus — 10
Minuten sind rund 4.500 Bilder je Grow (ADR-0009), das schaltet man ein.

Fällt beides zusammen, gewinnt das **Referenzbild**: es ist der Vergleichspunkt zwischen
den Tagen, ein Intervallbild gibt es zehn Minuten später wieder.

**Der Zustand steht in der Datenbank, nicht im Speicher.** Wann zuletzt aufgenommen
wurde, leitet sich aus `max(captured_at)` je Kamera und Art ab. Deshalb nimmt ein Neustart
nicht sofort wieder auf, und ein Referenzbild, das ein Stromausfall um 11:59 verhindert
hat, wird nachgeholt — ein Merker im Speicher wüsste nicht, dass es fehlt.

**Abschalten hat einen eigenen Endpunkt** (`DELETE /cameras/{id}/schedule`), weil `null`
in einem `PATCH` von „nicht mitgesendet" nicht zu unterscheiden ist. Ein Formular mit
leerem Feld würde sonst still die Intervallaufnahme abschalten.

`POST /cameras/{id}/capture` antwortet **auch bei einer gescheiterten Aufnahme mit 200**;
der Grund steht dann in `last_error`. Eine Kamera, die kein Bild liefert, ist ein Zustand
der Anlage und kein Fehler des Aufrufs. Der erste Fehlversuch erzeugt **ein** Ereignis in
der Timeline, nicht eines je Zyklus (die Lehre aus WP-042).

In der Oberfläche steht die Kameraliste in `/setup`, mit der **letzten Aufnahme als
Bild**. Das ist keine Zierde: eine Kameraliste ohne Bild sagt nur, dass jemand etwas
eingetragen hat.

### Wo die Bilder liegen — und warum nicht in der Datenbank

```bash
MOTHERPLANT_MEDIA_ROOT=/data/media    # im Compose-Stack das Volume `media-data`
MOTHERPLANT_MAX_IMAGE_MB=10
```

**ADR-0009** wägt das aus. Kurz: eine Intervallaufnahme über 90 Tage sind 2.000–4.500
Bilder, bei 2 MB also 4–9 GB je Grow. Als Blobs in PostgreSQL bewegt jedes `pg_dump`
diese Menge, und auf einer Box in Raspberry-Pi-Klasse (ADR-0001) ist das der Unterschied
zwischen einem Backup, das jemand macht, und einem, das niemand macht. Timelapse
braucht die Bilder ausserdem als Dateien, weil ffmpeg sie so liest.

**Damit umfasst ein Backup zwei Dinge:** `pg_dump` **und** das Medien-Verzeichnis. Das
ist der bezahlte Preis, keine Fussnote.

### Die Regel, aus der alles Übrige folgt

**Die Datenbankzeile ist die Wahrheit darüber, welche Bilder es gibt.** Die Datei ist der
Inhalt. Wer Bilder auflistet, liest die Datenbank — nie das Verzeichnis, sonst gilt ein
halb geschriebenes Bild als vorhanden.

- Schreiben: erst die Datei, dann die Zeile. Scheitert die Zeile, wird die Datei
  zurückgenommen.
- Löschen: erst die Zeile, dann die Datei. Scheitert die Datei, wird das geloggt.
- `GET /images/orphans` **benennt** Abweichungen in beiden Richtungen. Eine Datei ohne
  Zeile ist Müll; eine Zeile ohne Datei ist ein kaputtes Bild.
- Fehlt die Datei bei vorhandener Zeile, antwortet der Abruf mit **410**, nicht 404.
  „War da, ist weg" statt „gab es nie" — 404 wäre eine Falschaussage, die den Fehler
  versteckt.

### Format und Grösse

Erlaubt sind JPEG, PNG und WebP, geprüft **am Inhalt** und nicht an der Endung: eine
Endung ist eine Behauptung des Absenders, ein `Content-Type` ebenso. Die Prüfung liest
die ersten Bytes und braucht dafür keine Bildbibliothek — eine solche an einem offenen
Endpunkt wäre eine grosse Angriffsfläche für eine kleine Aufgabe.

Die Abmessungen sind ein **Nebenprodukt und dürfen fehlen**. Ein gültiges Bild, dessen
Größe hier nicht ablesbar ist, wird angenommen; ein Parser, der an einer Nebeninformation
scheitert und deshalb die Aufnahme verwirft, wäre die falsche Strenge.

### Timelapse und Tagesvergleich (WP-028c)

```bash
# Die Bildfolge — Reihenfolge, nicht Bilddaten (ADR-0010)
curl "http://localhost:8000/api/v1/images/timelapse?grow_id=$GROW"
curl "http://localhost:8000/api/v1/images/timelapse?grow_id=$GROW&kind=all&hour=12"

# Videodatei — nur mit ffmpeg, sonst 503 mit Grund
curl "http://localhost:8000/api/v1/images/timelapse/video?grow_id=$GROW" -o timelapse.mp4

curl "http://localhost:8000/api/v1/images/compare?grow_id=$GROW&day_a=1&day_b=14"
```

**Das Timelapse läuft im Browser, nicht als Videodatei.** `GET /images/timelapse` liefert
nur die Reihenfolge — IDs, Aufnahmezeit, Tagesnummer —, und `/bilder` spielt sie ab. Alle
Bilder in einer Antwort wären bei 4.500 Aufnahmen à 2 MB rund 9 GB.

**Standardmässig gehen nur Referenzbilder ein.** Ein Timelapse aus allen Bildern zeigt vor
allem das Licht an- und ausgehen; die Pflanze ist darin die kleinere Bewegung. `kind=all`
ist die ausdrückliche Wahl (`kind=` leer wäre ein Validierungsfehler, und `kind`
weglassen heisst „Standard"). Mit `hour=12` wird je Tag die Aufnahme genommen, die dieser
**Ortszeit**-Stunde am nächsten liegt — so entsteht aus Intervallbildern nachträglich eine
Reihe zur gleichen Tageszeit.

### ffmpeg ist optional

```bash
docker compose -f docker/docker-compose.yml exec backend apt-get update
docker compose -f docker/docker-compose.yml exec backend apt-get install -y ffmpeg
```

ffmpeg liegt **nicht** im Image: gemessen wächst `python:3.12-slim` von 148 MB auf
567 MB — ein Zuwachs von 419 MB für eine Funktion, die die meisten selten brauchen. Auf
einer Box in Raspberry-Pi-Klasse (ADR-0001) ist das kein Detail. Die vollständige
Abwägung steht in [ADR-0010](adr/0010-timelapse.md).

Ohne ffmpeg antwortet `/images/timelapse/video` mit **503 und dem Grund**, und die
Oberfläche zeigt den Export-Knopf gar nicht — ein Knopf, der in einen Fehler führt, ist
schlechter als keiner. `GET /health` weist unter `kameras` aus, ob ein Export möglich ist.

**Die zwei ffmpeg-Tests laufen nur, wo ffmpeg installiert ist** (`skipif`). Ohne ffmpeg
wird stattdessen geprüft, dass die Antwort 503 ist und den Weg nennt. Wer den Exportpfad
prüfen will, installiert ffmpeg im Entwicklungscontainer (siehe oben) — die Tests nehmen
sich dann von selbst dazu. Der Container des Qualitätsgates wird jedes Mal neu erzeugt
und hat kein ffmpeg; dort überspringen sie.

### Tagesvergleich

Tagesnummern und keine Kalenderdaten — dieselbe Sprache wie die Timeline („DAY 12", §25).
Bevorzugt wird das **Referenzbild** des Tages; gibt es keines, wird die erste Aufnahme
genommen **und das gesagt** (`note`). Ein Vergleich zwischen einer Aufnahme um 03:00 und
einer um 12:00 zeigt vor allem das Licht, und als Wachstum gelesen wäre das eine falsche
Aussage.

`camera_id` grenzt auf eine Kamera ein: zwei Kameras im Zelt zeigen zwei Ansichten, und
ein Vergleich zwischen ihnen zeigt den Standortwechsel.

### Bilder ohne Kamera

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/fill_images.py
```

Legt Referenz- und Intervallbilder mit wachsender „Canopy-Fläche" an (Optionen:
`IMAGES_GROW`, `IMAGES_DAYS`, `IMAGES_PER_DAY`, `IMAGES_HOUR`) und legt dafür die Kamera
`sim-cam-01` an, falls sie fehlt.

Die Bilder kommen aus **demselben Generator wie die Simulationskamera**
(`drivers/camera_simulation.render`). Der Unterschied ist der Weg: das Skript schreibt
direkt in die Ablage und legt einen ganzen Zeitraum auf einmal an — für „gib mir 14 Tage
Bilder, damit ich ein Timelapse ansehen kann". Die Kamera nimmt einzeln und über den
normalen Weg auf; alles, was das Aufnehmen selbst prüft, geht über sie.

## Energie und Stromkosten (Spec §39)

```bash
curl "http://localhost:8000/api/v1/costs/summary?grow_id=$GROW"
```

Auf dem Dashboard steht die Karte „Energie heute" — die Darstellung aus §39
(„Light 1.42 kWh   Exhaust 0.31 kWh   Total 1.93 kWh").

### Jede Zahl sagt, woher sie kommt

Energie entsteht auf drei Wegen, und das ist der Kern dieses Features:

| Fall | Was passiert | In der Antwort |
|------|--------------|----------------|
| Gerät **misst** Leistung | `power_w` vom Treiber | `measured_kwh` |
| Gerät hat `rated_power_w` | linear geschätzt aus Nennleistung × Ausgang | `estimated_kwh` |
| **Keins von beidem** | keine Energie, keine Schätzung | `without_power_data` |

Der dritte Fall ist der gefährlichste: der Verbrauch fehlt in `total_kwh` **vollständig**,
und die Zahl sieht trotzdem vollständig aus. Darum nennt jede Antwort diese Geräte beim
Namen, und die Dashboard-Karte zeigt sie als Warnung.

Der zweite ist der häufigste. 30 EUR gemessen und 30 EUR geschätzt sind nicht dieselbe
Aussage — wer eine Anlage optimiert, muss wissen, welche er vor sich hat. Die Karte
schreibt darum „88 % davon geschätzt" unter die Summe.

### Preis und Kosten

```bash
curl -X PATCH "localhost:8000/api/v1/grows/$GROW" -H 'Content-Type: application/json' \
  -d '{"electricity_price_per_kwh": 0.33}'
```

**Ohne Preis gibt es keine Kosten** (`cost: null`). Ein geratener Standardpreis erzeugt
eine Zahl, die aussieht wie eine Rechnung und keine ist — und niemand prüft sie nach
(Spec §6: Preise gehören in die Konfiguration, nie in den Code).

### Woher die Rohdaten kommen

`DeviceManager._write_output_point` schreibt bei jeder Änderung und sonst alle 300 s einen
Punkt in `device_output`. Der Punkt trägt die Energie des **abgelaufenen** Intervalls,
gerechnet mit der Leistung, die währenddessen anlag — dazu `energy_estimated` (woher die
Zahl kommt) und `on_seconds` (wie lange das Gerät in diesem Intervall lief).

Zwei Dinge, die dabei zählen und beide einmal falsch waren:

- **Betriebsstunden nicht aus der Zahl der Stichproben rechnen.** Geschrieben wird auch bei
  jeder Änderung, und eine Lichtrampe erzeugt viele Punkte. Der erste Versuch ergab am
  laufenden Stack 15,83 Betriebsstunden an einem Tag, der erst 13,4 Stunden alt war.
- **Kein Continuous Aggregate für Energie.** Der erste Entwurf hatte einen, nach dem
  Vorbild der Messwert-Aggregate. Eine Aggregation materialisiert bis zu einem
  Wasserzeichen; nachträglich eingefügte Zeilen davor sind unsichtbar, bis der nächste
  Refresh läuft. Gemessen: 3.121 eingefügte Wattstunden, **241** zurückbekommen. Und die
  Verdichtung lohnt nicht — bei 207.609 Zeilen kostet die Summe über einen ganzen Grow
  40 ms, und sie läuft höchstens einmal je Minute.

Der Zeitpunkt eines Punktes ist das **Ende** seines Intervalls. Die Zeitraumgrenze ist
darum `> since` und `<= until`: bei zwei aneinander grenzenden Tagesauswertungen wäre
derselbe Punkt sonst zweimal gezählt, und die Summe der Tage wäre grösser als der Grow.

„Heute" ist der Kalendertag der Anlage (**Ortszeit**). In UTC gerechnet begänne der Tag in
Mitteleuropa um 02:00 Ortszeit, und zwei Stunden Lampenlauf fielen dem Vortag zu.

## Insights: was der Anlage auffällt (Spec §29)

```bash
curl "localhost:8000/api/v1/insights?grow_id=$GROW"
curl -X POST "localhost:8000/api/v1/insights/analyse?grow_id=$GROW"   # Probelauf
curl -X POST "localhost:8000/api/v1/insights/$ID/acknowledge"
```

Auf dem Dashboard steht die Karte „Aufgefallen" — **nur wenn etwas aufgefallen ist**. Eine
Karte „keine Auffälligkeiten" wäre eine Zeile, die jeden Tag dasteht und irgendwann nicht
mehr gelesen wird.

Im Betrieb läuft die Analyse alle zehn Minuten über die aktiven Grows.

### Ein Insight handelt nicht

Er ist eine Beobachtung auf Autonomie-Level 1 (§3): „das ist mir aufgefallen". Der Weg zur
Aktion führt über Empfehlungen (§31) und die Autonomie-Level — **nie** direkt. Wer diesem
Modul eine Schaltfunktion gibt, umgeht die Safety Policy (ADR-0004) und das Audit Log.

### Was „normal" ist, ist die Vorgeschichte dieses Grows

Kein fester Schwellwert: ein Grow im Zelt mit 200 W hat andere Raten als eines im Keller, und
ein Schwellwert, der für beide passt, passt für keinen. Verglichen wird mit den letzten sieben
Tagen **dieses** Grows.

**Median und MAD statt Mittelwert und Standardabweichung.** Die Standardabweichung wird von
genau den Spitzen aufgebläht, die gesucht werden — eine einzige Stunde mit +5 %/10 min hebt
die Schwelle so weit, dass die nächste nicht mehr auffällt.

Drei Fälle, und der dritte ist der wichtigste:

| Vorgeschichte | Regel |
|---------------|-------|
| mit Streuung | mehr als 4 robuste Sigma über dem Üblichen |
| ohne Streuung, Median > 0 | mindestens **dreifach** des Üblichen |
| ohne Streuung, Median 0 | **keine Aussage** |

Der zweite Fall ist beim Testschreiben entstanden: mein erster Entwurf setzte einen kleinen
Boden auf die Streuung, und eine künstlich ruhige Reihe löste damit einen Insight aus. Der
dritte ist Absicht — eine Vorgeschichte ohne jede Bewegung sagt nicht, was eine
ungewöhnliche Bewegung wäre; „ein Sensor stand still" und „die Umgebung war stabil" sind von
dort nicht zu unterscheiden.

### Belege gehören dazu (§55)

„Feuchte steigt ungewöhnlich schnell" ohne Zahlen ist eine Behauptung. `evidence` trägt die
aktuelle Rate, das Übliche, die Streuung, die angewandte Regel und die Zahl der
Vergleichswerte — damit jemand **widersprechen** kann.

### Ein anhaltender Zustand ist ein Insight

Nicht einer je Zyklus: bei einem offenen werden `last_seen_at`, `occurrences`, Text und Belege
fortgeschrieben, `first_seen_at` bleibt („seit wann" ist die halbe Information). Die Lehre aus
WP-042, wo 7.800 gleiche Audit-Zeilen an einem Tag entstanden sind — diesmal von Anfang an.

Was nicht mehr auffällt, wird **geschlossen, nicht gelöscht** (§41). Und ein Lauf schliesst
nur die Arten, die er auch geprüft hat — sonst wären die Beobachtungen aus WP-020b nach dem
ersten Zyklus „vorbei", ohne dass jemand nachgesehen hat.

### Sensoren, die auseinanderlaufen

Verglichen werden Sensoren derselben Messgrösse; die Schwelle ist ein Zehntel des
Messbereichs aus `sensor_type`. **Zonen werden genannt, nicht ausgeschlossen:** zwei Fühler in
Canopy und Root Zone *sollen* verschieden messen (§22) — der Insight sagt das und überlässt
die Deutung dem Menschen. Sie herauszurechnen hiesse, den häufigsten echten Fund zu
verstecken: zwei Fühler in derselben Zone, von denen einer driftet.

### Beide Detektoren lesen Rohdaten, kein Aggregat

Eine Aggregation materialisiert bis zu einem Wasserzeichen; nachträglich eingefügte Zeilen
davor sind unsichtbar, bis der nächste Refresh läuft. Für eine Aussage darüber, was „üblich"
ist, wäre das eine Vorgeschichte mit Löchern. **Derselbe Grund hat den Grow-Report auf
Rohdaten umgestellt** — gemessen 145 ms für 518.000 Zeilen, also gut eine halbe Sekunde für
einen ganzen Grow. Aufgefallen ist es in der Testreihe: ein Test aktualisierte das Aggregat,
und ein späterer fand seine eigenen Messwerte nicht mehr.

## Grow-Report (Spec §41)

```bash
curl "http://localhost:8000/api/v1/grows/$GROW/report"
```

Auf dem Dashboard steht die Karte „Grow-Report" — immer, mit Hinweis, solange der Grow
läuft. §41 sagt „automatisch nach Abschluss"; das heisst, dass der Report am Ende
vollständig vorliegt, nicht dass er vorher fehlt.

**Der Report wird bei jedem Aufruf gerechnet, nicht eingefroren.** Ein Schnappschuss am
Ende wäre in genau dem Moment falsch, in dem jemand die letzte Rechnung nachträgt —
Wasserposten kommen verspätet. Darum trägt die Antwort `computed_at`; wer einen festen
Stand braucht, exportiert ihn (WP-036).

### Klimastabilität wird je Phase gerechnet

`DerivedMetricsEngine.compute_stability` prüft gegen die Ziele der **aktuellen** Phase. Über
einen ganzen Grow angewandt legte das ein Blütenziel auf Sämlingsdaten — eine Zahl, die
aussieht wie eine Bewertung und keine ist. Der Report rechnet je Phase gegen **deren**
Zielbereiche und fasst gewichtet zusammen; `stability_by_phase` liefert die Einzelwerte mit,
damit die Gesamtzahl aufschlüsselbar bleibt.

Gewichtet wird mit der **Zahl der Messwerte**, nicht mit der Dauer: eine Phase, in der der
Sensor drei Tage ausgefallen war, soll nicht so zählen wie eine mit durchgehender Messung.
Ungewichtet wäre eine zweitägige Anfangsphase so schwer wie acht Wochen Blüte.

Nicht bewertet werden Phasen **ohne Zielbereiche**, **ohne Messwerte** — und **ohne
Startzeitpunkt**. Der letzte Fall ist am laufenden Stack aufgefallen: der erste Entwurf
setzte ersatzweise den Grow-Start ein, und dadurch bekamen zwei Phasen dieselben 20
Messwerte und dieselben 91,7 %. Die Blüte wurde bewertet, obwohl sie noch nicht begonnen
hatte. Eine geplante Phase ist kein Ergebnis.

### Was nicht gerechnet werden konnte, steht im Report

`missing` ist der wichtigste Teil der Antwort. „Water 0.0 L" behauptet, es sei nicht
gegossen worden; „nicht erfasst" sagt die Wahrheit. Genannt werden: fehlende Wassermenge,
fehlender Strompreis, der geschätzte Anteil der Energie und fehlende Messwerte.

Die **Wassermenge** kommt aus den Kostenposten (`category=water`, `quantity` in Litern) und
nur, wenn sie vollständig ist — dieselbe Regel wie in der Kostenauswertung.

**Mittelwerte** kommen aus `measurement_1h` und sind mit `samples` gewichtet: der Mittelwert
von Stundenmittelwerten ist nur dann der Mittelwert der Messwerte, wenn jede Stunde gleich
viele hat.

**Eingriffe** zählen `repeat_count` mit (WP-042): ein anhaltender Zustand ist ein Eintrag
mit Zähler, und ohne ihn hinge die Zahl an der Entprellung — womit zwei Grows nicht
vergleichbar wären, was ihr ganzer Zweck ist (§42).

## Experiment (Spec §43)

```bash
curl -X PATCH "localhost:8000/api/v1/grows/$GROW" -H 'Content-Type: application/json' \
  -d '{"is_experiment": true,
       "experiment_question": "Senkt vorgezogene Abluft die Feuchtespitzen?",
       "experiment_primary_metric": "energy_per_day",
       "baseline_grow_id": "'$BASELINE'"}'

curl "localhost:8000/api/v1/grows/$GROW/experiment"
```

Eingerichtet wird in `/setup` (Karte „Experiment"), das Ergebnis steht auf dem Dashboard —
aber nur bei einem Grow, der als Experiment markiert ist.

### Eine Primary Metric muss messbar sein, sonst ist sie Beschriftung

`experiment_primary_metric` ist freier Text. Ist der Wert ein **bekannter Schlüssel**, wird
er ausgewertet; ist er freier Text, sagt die Antwort das und zeigt stattdessen den
vollständigen Vergleich (§42). Auswertbar:

`energy_per_day`, `energy_total`, `water_per_day`, `water_total`, `cost_total`,
`stability`, `avg_temperature`, `avg_humidity`, `manual_interventions`,
`automation_interventions`

Jeder Schlüssel verweist auf **eine Zeile des Vergleichs** — dieselbe Rechnung, dieselbe
Richtung. Ein Test hält das fest: wird eine Zeile umbenannt, liefert das Experiment sonst
„nicht erfasst", was formal richtig und in der Sache ein Fehler ist.

Freier Text bleibt erlaubt. Das Beispiel aus §43 („RH peaks after lights-off") braucht den
Lichtplan und eine Spitzenerkennung — eine eigene Kennzahl, kein Nebenprodukt. Eine Frage
aufzuschreiben, die die Plattform nicht messen kann, ist besser, als sie nicht
aufzuschreiben.

### Was das Ergebnis behaupten darf

**Ein Lauf je Bedingung ist ein Hinweis, kein Beweis.** Der Urteilssatz kommt vom Server,
damit er überall gleich lautet, und unterscheidet vier Fälle:

| Fall | Antwort |
|------|---------|
| Ein Wert fehlt | „Keine Aussage" — „nicht erfasst" ist kein Ergebnis |
| Kennzahl ohne Richtung | nur der Unterschied — eine Ø-Temperatur ist nicht „besser", wenn sie höher ist |
| Unterschied < 5 % | „kein nennenswerter Unterschied" |
| sonst | besser/schlechter, **als Hinweis**, mit Verweis auf die Einschränkungen |

Die Schwelle von 5 % (`RELEVANT_PERCENT`) ist eine Festlegung und keine Messung: darunter
liegt der Unterschied in der Unsicherheit der Eingangsdaten — geschätzte Energie,
Sensorabdeckung und Wetter bewegen mehr als das. Eine Auswertung, die 2 % als Erfolg
meldet, meldet Rauschen.

`baseline_grow_id` liess sich bis WP-030c nur beim **Anlegen** setzen. Das ist die falsche
Reihenfolge: erst läuft ein Grow, dann fällt jemandem der Vergleich ein.

## Grow-Vergleich (Spec §42)

```bash
curl "http://localhost:8000/api/v1/grows/compare?ids=$A,$B"
```

In der Oberfläche: die Seite `/vergleich`.

**Es gibt keinen Sieger, und das ist Absicht.** Zwei Grows unterscheiden sich in Dauer,
Genetik, Jahreszeit und Aufmerksamkeit; aus einem Unterschied folgt keine Ursache. Die
Antwort markiert darum keine Spalte als besser und nennt je Kennzahl eine **Richtung** nur
dort, wo sie eindeutig ist:

| Kennzahl | Richtung |
|----------|----------|
| Energie, Wasser, Kosten | niedriger ist besser |
| Klimastabilität | höher ist besser |
| Dauer, Ø-Werte, Eingriffe | **keine** |

Bei manuellen Eingriffen gibt es keine Richtung: wenige können eine gut eingestellte Anlage
bedeuten oder einen Grow, um den sich niemand gekümmert hat.

### Absolut und je Tag

Jede Mengenkennzahl steht zweimal. Ein Grow, der 60 Tage lief, verbraucht weniger als einer
mit 104 Tagen, ohne sparsamer zu sein — die Zeile „je Tag" ist die vergleichbare. Genau
diese Verwechslung macht einen Vergleich gefährlich.

### `caveats` ist der wichtigste Teil der Antwort

Genannt werden: unterschiedliche Dauer (ab drei Tagen Abstand), laufende Grows, fehlende
Wassermenge, geschätzte Energie, unterschiedlich viele bewertete Phasen, fehlende
Klimastabilität — und immer zum Schluss der Satz, dass ein Unterschied keine Ursache ist.
Ohne diese Liste liest jemand aus „83 kWh gegen 94 kWh" eine Verbesserung, die nur eine
kürzere Laufzeit ist.

**`null` heisst „nicht erfasst" und nie 0.** Ein Grow ohne Geräte stand im ersten Entwurf
mit „0.0 kWh" neben einem mit 3,67 kWh und sah damit aus wie der sparsamere.

Der Vergleich rechnet **nicht selbst**, sondern baut je Grow den Report
(`analytics/report.py`). Zwei Wege zu denselben Zahlen wären zwei Wahrheiten, und die eine
würde irgendwann angepasst und die andere nicht.

**`/grows/compare` muss vor `/grows/{grow_id}` deklariert sein.** FastAPI prüft in
Deklarationsreihenfolge; sonst antwortet der Vergleich mit „Grow unbekannt" (live passiert,
ein Test hält die Reihenfolge fest).

### Der ganze Grow in einer Datei

```bash
curl "localhost:8000/api/v1/export/$GROW/archive.zip" -o grow.zip
curl "localhost:8000/api/v1/export/$GROW/archive.zip?format=ndjson" -o grow.zip
```

Enthalten: das Manifest, je Tabelle eine Datei und **die Bilder**. Das ist „den kompletten
Grow als Datensatz exportieren" aus §75, wörtlich genommen — vorher waren es sechs Downloads
und die Bilder gar nicht.

Das Archiv entsteht über einen **nicht rückspulbaren Strom**: bei 4–9 GB Bildern je Grow
(ADR-0009) darf nichts erst vollständig im Speicher oder auf der Platte stehen. Texte werden
komprimiert, **Bilder nicht** — PNG und JPEG sind es schon, und ein zweiter Durchlauf kostet
Rechenzeit für ein Prozent.

**Zwei Fallen stecken in dem Puffer, der die ZIP-Bytes weitergibt**, und beide haben live
zugeschlagen:

- **Kein `__len__`.** Damit ist ein leeres Objekt *falsy*, und `zipfile` prüft intern
  `if not self.fp` — der leere Puffer galt als geschlossene Datei, und das Archiv scheiterte
  mit „Attempt to use ZIP archive that was already closed", bevor ein Byte geschrieben war.
  Die Grösse steht darum in `pending`.
- **`tell()` zählt alle je geschriebenen Bytes**, nicht die im Puffer. `zipfile` notiert
  damit, wo ein Eintrag beginnt; nach dem ersten `drain()` hätte die Puffergrösse wieder 0
  gemeldet, und alle Offsets im Archiv zeigten auf den Anfang. Das Ergebnis war tückisch:
  38 KB Datei, `testzip()` sagte „in Ordnung", `namelist()` war **leer**.

### Parquet — optional, wie ffmpeg

```bash
curl "localhost:8000/api/v1/export/$GROW/measurements.parquet" -o messwerte.parquet
# ohne pyarrow: 503 mit Grund und Weg

docker compose -f docker/docker-compose.yml exec backend pip install pyarrow
```

**Gemessen: `pyarrow` kostet 197 MB im Image** (Basis 148 MB). Das Image mehr als zu
verdoppeln, damit jede Installation ein Format hat, das die meisten nie brauchen, ist der
falsche Handel — dieselbe Entscheidung wie bei ffmpeg (419 MB, ADR-0010) und `pg_dump`
(85 MB, ADR-0012). Ist `pyarrow` da, erscheint der Knopf; ist es nicht da, sagt der Endpunkt
warum. `GET /export/{grow}/manifest` weist es unter `parquet` aus, und die Oberfläche zeigt
den Knopf nur dann.

**Warum überhaupt:** bei 2,3 Millionen Messwerten sind es ~150 MB CSV gegen ~10–20 MB
Parquet, Zeitstempel bleiben Zeitstempel (`timestamp[us, tz=UTC]`), und ein Werkzeug liest
nur die Spalten, die es braucht. Genau bei Zeitreihen ist CSV am schwächsten.

**Das Schema kommt aus den Spaltentypen, nicht aus den Werten.** Arrow würde eine Spalte, die
im ersten Block nur `None` enthält, als `null` ableiten und am zweiten Block scheitern — bei
`power_w` ist das der Normalfall. Ein Test prüft, dass eine leere Spalte ihren Typ behält.

Parquet **streamt nicht**: das Format schreibt Fusszeilen mit Spaltenstatistiken und braucht
ein rückspulbares Ziel. Die Datei entsteht temporär und wird danach ausgeliefert — der Preis
des Formats, und der Grund, warum CSV und NDJSON die Standardwege für grosse Zeiträume
bleiben.

## Backup (Spec §65)

```bash
scripts/backup.sh                 # schreiben, prüfen, zurückspielen
scripts/backup.sh --no-verify     # nur schreiben (ungeprüft)
BACKUP_DIR=/mnt/nas scripts/backup.sh
```

Der Lauf macht drei Dinge, und das dritte ist der Grund für das Skript:

1. Daten (`data/<tabelle>.ndjson`) und Bilder (`media/`) nach `BACKUP_DIR/<zeitstempel>`
2. Prüfsummen gegen das Manifest — billig, fängt kaputte oder halb kopierte Dateien
3. **Zurückspielen in eine Wegwerf-Datenbank**, Zeilen vergleichen, Bilder auf Waisen prüfen

**Ein Backup gilt erst als Backup, wenn es zurückgespielt wurde.** Ohne Schritt 3 ist es
eine Vermutung — und man merkt es in dem Moment, in dem man es braucht.

### Der Zeitplan (WP-037b)

```bash
MOTHERPLANT_BACKUP_ENABLED=true      # Standard: an
MOTHERPLANT_BACKUP_DIR=/backups      # ein NAS ist ein Mount — damit ist §65 erledigt
MOTHERPLANT_BACKUP_INTERVAL_H=24
MOTHERPLANT_BACKUP_KEEP=7
MOTHERPLANT_BACKUP_MIN_FREE_GB=2
```

**Standard an.** Local First heisst, dass niemand ein zweites System betreut (§1) — ein
Backup, das jemand einschalten muss, ist auf einem Gerät ohne Betreuung keins.

Drei Eigenschaften, die alle einen Grund haben:

- **Der Zustand kommt aus dem Dateisystem**, nicht aus dem Speicher: „wann war das letzte
  Backup" steht im Manifest des neuesten Ordners. Ein Merker im Prozess stünde nach einem
  Neustart auf „nie" und würde sofort wieder sichern; ein verpasstes Backup wäre vergessen.
  Dieselbe Lehre wie beim Kamera-Zeitplan (WP-028b), und ein Test baut dafür wirklich einen
  zweiten Scheduler.
- **Aufräumen ist Pflicht.** Ein Zeitplan ohne Aufräumen füllt die Platte leise. `keep = 0`
  wird als 1 behandelt: eine Konfiguration, die alle Backups löscht, wäre schlimmer als eine
  volle Platte — die volle Platte merkt man. Ein Ordner ohne Manifest zählt nicht als Backup
  und darf beim Aufräumen kein echtes verdrängen.
- **Platz wird vorher geprüft.** Bleibt weniger als `BACKUP_MIN_FREE_GB` frei, wird nicht
  gesichert und die Meldung sagt es. Ein Backup, das die Platte füllt, nimmt die Anlage
  mit — der einzige Fall, in dem eine Schutzfunktion den Schaden anrichtet.

**`GET /health` nennt das Alter des letzten Backups**, und das ist der wichtigste Teil: ein
Zeitplan, der still ausgefallen ist, sieht genau wie einer aus, der läuft. Älter als zweimal
das Intervall heisst `degraded`; ein Fehler des letzten Laufs bleibt sichtbar, auch wenn ein
älteres Backup daliegt — „es gibt ein Backup" und „das Sichern funktioniert" sind zwei
Aussagen.

Der Zeitplan prüft **nicht** durch Zurückspielen. Das kostet eine Wegwerf-Datenbank und
gehört dorthin, wo jemand zusieht: `scripts/backup.sh`.

### Warum kein `pg_dump`

[ADR-0012](adr/0012-backup.md) wägt es ab, mit Zahlen: `postgresql-client` kostet **85 MB**
im Image und liefert Version **17.11** gegen einen Server **16.6**. Das passende `pg_dump
16.6` liegt im Datenbank-Container — erreichbar nur über den Docker-Socket, und den einem
Anwendungscontainer zu geben ist kein Handel für ein Backup.

Stattdessen sichert die Anlage ihre Daten mit eigenen Mitteln: Tabellen als NDJSON,
**Tabellenliste aus `Base.metadata.sorted_tables`** (jede neue Tabelle ist automatisch dabei,
Reihenfolge topologisch nach Fremdschlüsseln), Bilder als Dateien.

Wer ein byte-genaues Dump oder Point-in-Time-Recovery will, nimmt den Datenbank-Container
direkt — der hat das passende Werkzeug:

```bash
docker compose -f docker/docker-compose.yml exec -T db \
  pg_dump -U motherplant -Fc motherplant > motherplant.dump
```

### Restore

**Das Schema kommt aus den Migrationen, nicht aus dem Backup.** Die Reihenfolge ist darum:

```bash
# 1. leere Datenbank, 2. Schema, 3. Daten
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py verify --target /backups/<zeitstempel>
```

Der Schritt, den man vergisst, ist der erste. Hypertables, Continuous Aggregates und
Retention-Policies stehen in den Migrationen — kein `INSERT` stellt sie wieder her.

**Ein Restore ist ein Rückschritt, kein Zusammenführen.** Alles, was nach dem Backup
entstanden ist, ist danach weg; zwei Tests halten das ausdrücklich fest.

Der Weg in die **laufende** Installation fragt darum nach:

```bash
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py restore --target /backups/<zeitstempel>
# → nennt die Zahl der Zeilen, die ersetzt würden, und wie viele davon NACH dem Backup
#   entstanden sind. Führt nichts aus.

… restore --target /backups/<zeitstempel> --force     # jetzt wirklich
```

Dieselbe Haltung wie beim Löschen mit Historie (WP-043): eine Warnung ohne Zahl liest man
weg. Aus einem fehlerhaften Backup gibt es keinen Restore — die Prüfsummen werden vorher
geprüft.

Continuous Aggregates sind nach einem Restore leer und füllen sich über ihre
Refresh-Policy. Lesend fällt das nicht auf, weil sie seit WP-045 in Echtzeit über die
Rohdaten hinweglesen.

### Was ein logisches Backup nicht kann

Es ist grösser und langsamer als `pg_dump -Fc` und nicht byte-identisch. Dafür ist es in
fünf Jahren mit jedem Werkzeug lesbar — dieselbe Haltung wie in §64, nur konsequent bis ins
Backup. Und man kann hineinsehen:

```bash
docker compose -f docker/docker-compose.yml exec backend \
  head -1 /backups/<zeitstempel>/data/grow.ndjson
```

## Export (Spec §64)

```bash
curl "localhost:8000/api/v1/export/$GROW/manifest"
curl "localhost:8000/api/v1/export/$GROW/measurements.csv" -o messwerte.csv
curl "localhost:8000/api/v1/export/$GROW/events.ndjson" -o ereignisse.ndjson
curl "localhost:8000/api/v1/export/$GROW/audit.csv?since=2026-08-01T00:00:00Z"
```

In der Oberfläche: die Karte „Daten exportieren" in `/setup`.

**Ein Export ist ein Grow als Datensatz** (§75). Die ganze Installation zu sichern ist etwas
anderes und heisst WP-037 — beides zu vermischen ergibt einen Export, der kein Backup ist,
und ein Backup, das niemand lesen kann.

### Das Manifest ist das Begleitpapier

`GET /export/{grow}/manifest` sagt **vor** dem Download, welche Tabellen es gibt, mit
welchen Spalten und wie vielen Zeilen — und **was nicht drin ist**: Bilder (die liegen als
Dateien, ADR-0009), Stromkosten (gerechnet, nicht erfasst), Kostenposten der Anlage
(gehören keinem Grow, ADR-0011). Ein Datensatz ohne Begleitpapier lässt genau diese Fragen
offen.

Der **Grow-Report** steckt im Manifest. Das ist der Grund, warum es ihn dort gibt: der
Report wird bei jedem Aufruf gerechnet und nicht eingefroren (WP-030a) — der Export ist der
feste Stand.

Ein leerer Export erklärt sich selbst (`notes`): „0 Zeilen" ohne Erklärung sieht aus wie ein
Fehler des Exports, und der nächste Schritt ist eine Suche an der falschen Stelle.

### Zwei Formate, beide ohne Werkzeug dieses Projekts lesbar

| Format | Wofür |
|--------|-------|
| CSV | Tabellenprogramm, `csv.reader`, R, Pandas |
| NDJSON | Skripte, zeilenweise Verarbeitung, `jq` |

**Kein JSON-Array**: das müsste der Empfänger ganz im Speicher halten, womit das Streaming
auf der Serverseite umsonst wäre. NDJSON hat einen eigenen Medientyp
(`application/x-ndjson`) — `application/json` wäre falsch, denn der Inhalt ist kein
JSON-Dokument, sondern eine Folge davon.

CSV wird mit `csv.writer` geschrieben und nicht per `join`: ein Komma, ein
Anführungszeichen oder ein Zeilenumbruch in einer Notiz zerstört sonst die Datei — und
genau solche Texte stehen in `events.note`. Ein Test liest die Ausgabe mit `csv.reader`
zurück.

### Streaming ist die Bedingung, nicht die Optimierung

Ein Grow über 90 Tage mit drei Sensoren im 10-Sekunden-Takt sind rund 2,3 Millionen
Messwerte, als CSV etwa 150 MB. Die Abfrage läuft mit `stream_results` in Blöcken von 2.000
Zeilen; der Speicherbedarf hängt nicht an der Grösse des Exports.

**Die Falle, die man nicht sieht:** eine `StreamingResponse` wird **nach** der
Endpunktfunktion abgearbeitet, und die per Dependency gelieferte Session ist dann
geschlossen. Wer sie trotzdem benutzt, bekommt einen Fehler mitten im Antwortstrom — nach
einem `200 OK` und mitten in der Datei. Der Empfänger hat dann eine abgeschnittene Datei,
die aussieht wie ein Export. Darum öffnet jeder Strom seine eigene Session aus
`context.database.session_factory`, und ein Test liest den Strom **ganz** und prüft die
letzte Zeile.

## Plugins (Spec §60)

```bash
curl http://localhost:8000/api/v1/plugins
```

Die Antwort nennt je Art, **was geladen ist und was nicht geladen werden konnte** — und
unter `planned` die Arten aus §60, die noch keinen Vertrag haben. Wer nach „Notification
Provider" sucht und nichts findet, weiss sonst nicht, ob er falsch gesucht hat.

### Ein Plugin schreiben

Zwei Wege, beide ohne Änderung am Kern:

| Weg | Wie |
|-----|-----|
| mitgeliefert | Datei in `drivers/` mit Modul-Attribut `PLUGIN` (Gerät) oder `CAMERA` (Kamera) |
| eigenes Paket | Entry-Point in `motherplant.drivers` bzw. `motherplant.cameras` |

Ein vollständiges Beispiel für den zweiten Weg steht in
[`examples/plugins/`](../examples/plugins/) — installierbar und ausprobierbar, samt
Schaltbefehl. Ein Beispiel, das man nicht laufen lassen kann, ist eine Behauptung.

### Der gemeinsame Kern

`core/plugins.py` hält, was jede Art braucht: Fund im Paket `drivers/`, Fund über
Entry-Points, Manifest (Schlüssel, Version, Beschreibung, Konfigurationsschema), und
**Fehler melden statt durchwerfen** — ein defektes Plugin darf den Hub nicht mitnehmen.

Ein Register (`devices/registry.py`, `media/camera.py`) bringt nur noch mit, was seine Art
ausmacht: den Vertrag, das Manifest und die Fabrik.

**Zwei Dinge, an denen man sich beim Erweitern stösst:**

1. **`KNOWN_ATTRIBUTES` in `core/plugins.py` muss jeden Attributnamen kennen.** In
   `drivers/` liegen alle Arten zusammen (ADR-0003); ein Modul ohne `PLUGIN` ist im
   Geräte-Register ein Fehler — **es sei denn**, es meldet sich unter einem anderen
   bekannten Namen an. Genau das ging beim Umbau auf den gemeinsamen Kern verloren:
   `GET /plugins` meldete `drivers.camera_simulation` wieder als „kein PLUGIN definiert".
   Ein Test hält die Liste vollständig.
2. **`missing_attribute_is_error` ist ein Parameter, keine Ausnahme.** Im Geräte-Register
   `True`, im Kamera-Register `False`. Wer das vereinheitlicht, verliert entweder die
   Meldung für einen wirklich defekten Treiber oder erzeugt Rauschen für jedes fremde
   Modul.

### Von den sechs Arten in §60 gibt es zwei

Gerätetreiber und Kameras. Das ist keine Lücke, sondern die Reihenfolge: ein Plugin-Typ
braucht erst einen Vertrag, gegen den er sich schreiben lässt. Was fehlt und woran es hängt,
sagt `GET /plugins` unter `planned`.

## Charts und Verdichtung (Spec §24)

Ein Chart über 30 Tage lädt nicht 260.000 Rohwerte je Sensor, sondern liest ein Continuous
Aggregate (`measurement_1m`, `_5m`, `_1h`; Migration 0002). Welches, entscheidet
`sensors/repository.pick_source` nach der Bucket-Grösse.

**Die Sichten müssen `materialized_only = false` haben** (Migration 0010, WP-045). Sonst
liest eine Abfrage nur den materialisierten Teil, und alles seit dem letzten Refresh fehlt
— gemessen: ein Messwert mit Zeitstempel `now()` war in `measurement_1m` und `_5m`
überhaupt nicht zu finden. Am rechten Rand eines Charts fehlten damit bis zu 2 Minuten
(6 h), 10 Minuten (24 h, 7 d) oder 1,5 Stunden (30 d).

Wer eine neue Verdichtung anlegt, setzt die Option ausdrücklich — der Standard von
TimescaleDB hat sich in 2.13 geändert, und der neue Standard ist für „live" falsch.

**Für Energie gibt es bewusst keine Verdichtung** (0008): dort fielen nachträglich
eingefügte Zeilen in einen schon materialisierten Bereich und blieben auch mit
Echtzeit-Aggregation unsichtbar. Messwerte kommen immer bei „jetzt" an und damit rechts vom
Wasserzeichen; Kostenkorrekturen und Datenimporte nicht.

## Kosten (Spec §40)

```bash
curl -X POST http://localhost:8000/api/v1/costs -H 'Content-Type: application/json' \
  -d '{"category":"water","label":"Gießwasser","amount":4.20,
       "quantity":81.2,"unit":"l","grow_id":"'$GROW'"}'

# Ohne grow_id: gehört der Anlage (ADR-0011)
curl -X POST http://localhost:8000/api/v1/costs -H 'Content-Type: application/json' \
  -d '{"category":"hardware","label":"LED 200 W","amount":209.00}'

curl "http://localhost:8000/api/v1/costs?grow_id=$GROW"
curl "http://localhost:8000/api/v1/costs?installation=true"
curl "http://localhost:8000/api/v1/costs/summary?grow_id=$GROW"
```

In der Oberfläche: die Seite `/kosten`.

### Zwei Summen, keine gemeinsame

`GET /costs/summary` antwortet mit `grow_total` (was dieser Grow verbraucht hat, **inklusive
gerechnetem Strom**) und daneben mit `installation_total` (was die Anlage gekostet hat).
Eine addierte Zahl gibt es nicht.

Der Grund steht in [ADR-0011](adr/0011-kosten.md): eine Lampe für 200 EUR läuft durch viele
Grows. Sie dem Grow zuzuschlagen, in dem sie gekauft wurde, macht den ersten Grow teuer und
alle folgenden billig — und ein Vergleich zweier Grows (§42), dessen ganzer Zweck die Frage
„welche Änderung hat etwas gebracht?" ist, zeigte dann vor allem, wann jemand eingekauft
hat. Eine Abschreibung über eine geratene Lebensdauer wurde ebenfalls verworfen: sie
verlangt eine Zahl, die niemand kennt, und multipliziert sie durch jeden Bericht.

`grow_id = null` heisst deshalb „gehört der Anlage". Für Hardware ist das der Standard; das
Formular schaltet von selbst darauf um, lässt sich aber übersteuern.

### Strom wird nicht eingetragen

`category = electricity` gibt es nicht — auch `strom` und `power` werden abgefangen. Die
Antwort ist 422 **mit Begründung**: Strom wird aus der Geräte-Zeitreihe gerechnet (§39,
WP-029a), und ein eingetragener Posten daneben wären zwei Wahrheiten über dieselbe Sache.
„Input should be 'water', 'consumable', …" wäre formal korrekt und nutzlos.

### Mengen (§41 zeigt „Water 81.2 L")

`quantity` und `unit` sind optional — „Ersatzfilter 12 EUR" braucht keine Menge. In der
Summe je Kategorie erscheint eine Menge nur, wenn **jeder** Posten der Kategorie eine hat
und alle dieselbe Einheit. Sonst wäre es ein Teilbetrag, der wie die ganze Menge aussieht:
„Verbrauchsmaterial 43,40 EUR, 50 l", wenn davon 24,50 EUR Dünger ohne Mengenangabe sind.
Genau das stand beim Prüfen am laufenden Stack da.

### Währung

```bash
MOTHERPLANT_CURRENCY=EUR
```

Eine je Installation, nicht je Posten. Mehrere Währungen in einer Summe brauchen Kurse,
Kurse brauchen einen Zeitpunkt und eine Quelle — Local First (§1) heisst, dass keine
Kernfunktion an einem Kursdienst hängt. Der Wert ist nur eine Beschriftung; gerechnet wird
mit Zahlen ohne Währungslogik.

## Zeitzone

```bash
MOTHERPLANT_TIMEZONE=Europe/Berlin
```

**Zeitstempel bleiben überall UTC** — in der Datenbank, in der API, im Protokoll. Diese
Angabe wird ausschliesslich gebraucht, um einen Zeitpunkt in eine **Tageszeit**
umzurechnen. Zwei Stellen tun das:

- der Lichtplan einer Phase (`on`/`off`, Spec §12),
- `conditions.time_between` einer Regel (Spec §18).

Beides ist Ortszeit gemeint. In UTC gerechnet läuft ein Lichtplan in Mitteleuropa im
Sommer zwei Stunden falsch und im Winter eine — ein Fehler, den man nicht am Code sieht,
sondern nur an der Pflanze. Der Standardwert ist `UTC`, damit nichts geraten wird.

Die Zeitzone gilt für die ganze Installation, nicht je Grow: Local First heisst eine Box
an einem Ort (ADR-0001). Kämen mehrere Standorte dazu, gehörte die Angabe an den Grow —
dann ist sie in `Settings` zu **entfernen** und nicht zu ergänzen, damit es nicht zwei
Wahrheiten gibt.

## Kennzahlen

```bash
curl "localhost:8000/api/v1/metrics/current?grow_id=$GROW"   # VPD, Trends, Score
curl "localhost:8000/api/v1/metrics/series?grow_id=$GROW&metric=vpd&range=24h"
```

Die Formeln stehen in `backend/core/psychrometrics.py` und sind gegen Tabellenwerte
getestet — nicht neu implementieren. Trends werden als Ausgleichsgerade über ein
20-Minuten-Fenster gerechnet und als Änderung **pro 10 Minuten** ausgegeben, weil
Regeln in dieser Einheit formuliert sind (Spec §17).

## Geräte

```bash
curl localhost:8000/api/v1/devices/status          # Zustand aller Geräte
curl localhost:8000/api/v1/devices/drivers         # verfügbare Treiber
curl localhost:8000/api/v1/devices/export          # Registry als YAML (Spec §10)
curl -X POST localhost:8000/api/v1/devices/import \
  -H 'Content-Type: application/yaml' --data-binary @devices.yaml
```

Es gibt **keinen** Endpunkt zum Schalten. Der einzige Weg zur Hardware führt über das
Actuation Gateway hinter der Safety Policy Engine (ADR-0004); das kommt mit WP-012.

## Nodes

Nodes werden **nicht angelegt, sondern entdeckt**: sobald ein Node auf
`grow/{grow}/node/{id}/status` oder `/available` veröffentlicht, trägt
`backend/devices/telemetry.py` ihn ein. Darum gibt es nur Lesezugriff — ein
`POST /nodes` wäre eine zweite Wahrheit neben der Hardware.

```bash
curl localhost:8000/api/v1/nodes                   # alle bekannten Nodes
curl "localhost:8000/api/v1/nodes?status=online"
curl localhost:8000/api/v1/nodes/node-01
```

Einen Node im Simulationsbetrieb von Hand entstehen lassen:

```bash
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -t "grow/001/node/node-zelt-a/status" \
    -m '{"uptime_s":120,"firmware":"0.2.0"}'
```

Ein Sensor **ohne** `node_id` ist per MQTT nicht erreichbar — der Ingest löst über
`sensor_id` oder über `node_id` plus Größe auf. Die Einrichtungsseite weist darauf hin;
in der Datenbank ist es erlaubt, weil Sensoren auch rein über die API gefüttert werden
können.

Ein Node kann jeden `external_key` nur einmal belegen (`uq_sensor_node_key`). Zwei
Temperatursensoren am selben Node brauchen darum unterschiedliche `external_key` —
`POST /sensors` antwortet sonst mit 409 und nennt den Sensor, der den Schlüssel hat.

## MQTT

Topic- und Nutzlastformat: [`docs/MQTT.md`](MQTT.md). Der Broker läuft im
Compose-Stack (Ports 1883 und 9001).

Einen Messwert von Hand einspeisen:

```bash
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -t "grow/001/node/canopy" \
    -m '{"measurements":{"temperature":25.4,"humidity":57.8,"co2":618}}'
```

Mithören:

```bash
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_sub -h localhost -t "grow/#" -v
```

`/health` zeigt Verbindung, empfangene Nachrichten, gespeicherte Messwerte und die
Anzahl nicht zugeordneter Werte. Letztere sind ein Konfigurationsfehler auf dem Node —
die betroffenen Topics stehen in `MqttTelemetryBridge.statistics.unresolved_topics`.

MQTT ist abschaltbar: `MOTHERPLANT_MQTT_ENABLED=false`. In Tests ist es standardmäßig
aus, damit kein Hintergrundtask an einem Broker hängt; die Datei
`tests/test_mqtt_integration.py` schaltet es selbst ein und überspringt sich, wenn
kein Broker antwortet.

### Home Assistant (Spec §63, WP-035)

```bash
MOTHERPLANT_MQTT_ENABLED=true
MOTHERPLANT_HOME_ASSISTANT_ENABLED=true
docker compose -f docker/docker-compose.yml up -d --force-recreate backend
```

Veröffentlicht MQTT-Discovery-Konfiguration für jeden aktiven Sensor (`sensor`) und jedes
aktive Gerät (`number` bei dimmbaren Geräten, `switch` sonst) unter
`homeassistant/...` — Home Assistants MQTT-Integration findet sie automatisch, sobald der
Broker erreichbar ist. Alle Entitäten eines Grows gruppieren sich unter einer Karte
(`device.identifiers`).

**Ein Schaltbefehl aus Home Assistant nimmt denselben Weg wie ein Klick in der eigenen
Oberfläche** — über `ActuationGateway.apply()`, Safety Policy, Audit Log (`actor_id:
"home-assistant"`). Kein zweiter, kürzerer Pfad zur Hardware (ADR-0004).

Von Hand mitlesen und schalten:

```bash
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_sub -h localhost -t 'homeassistant/#' -v

docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -t "motherplant/ha/device/exhaust-main/set" -m "77"
```

Sensoren nutzen Home Assistants eigenen `expire_after`-Mechanismus (aus
`Sensor.stale_after_s`, Spec §35) statt einer eigenen Verfügbarkeits-Meldung — bleibt ein
Wert länger aus, als die Anlage ihn für gültig hält, zeigt Home Assistant die Entität von
selbst als nicht verfügbar. Geräte haben das nicht; ihre Verfügbarkeit kommt aus
`DeviceHealthChanged` (`.../available`).

### Fremdgeräte mit eigenem MQTT-Vokabular (Shelly, WP-263)

Home Assistant (oben) ist eine **Brücke**: sie spiegelt Sensoren/Geräte in ein zweites
Schema. Ein Shelly Plug S/Plus/Gen3 dagegen ist selbst das Gerät — es bekommt einen
eigenen **Treiber** (`drivers/shelly.py`), der sein herstellereigenes MQTT-Vokabular
gegen den gemeinsamen `DeviceDriver`-Vertrag (ADR-0003) übersetzt, genau wie
`drivers/mqtt.py` es für das eigene Node-Protokoll tut. Kein zweiter Broker, keine
Änderung am Node-Protokoll (`docs/MQTT.md`) — nur ein zweites Vokabular auf demselben.

Das Shelly-eigene Schema (am Gerät selbst als „MQTT Topic Prefix" konfiguriert):

| Topic | Richtung | Bedeutung |
|-------|----------|-----------|
| `{prefix}/rpc` | Hub → Shelly | JSON-RPC-2.0-Anfrage, hier `Switch.Set` |
| `motherplant/shelly/{device_id}/rpc` | Shelly → Hub | Antwort auf die Anfrage (`src`-Feld der Anfrage) — nur zum Erkennen eines sofortigen Fehlers, s. u. |
| `{prefix}/status/switch:{n}` | Shelly → Hub | Zustandsmeldung bei jeder Änderung (`output`, ggf. `apower` in Watt) |
| `{prefix}/online` | Shelly → Hub | Last-Will-Topic, `true`/`false` |

**Der tatsächliche Zustand kommt immer aus `status/switch:{n}`, nie aus der
RPC-Antwort.** Eine angenommene RPC-Anfrage sagt nur, dass das Gerät den Befehl gesehen
hat — welchen Zustand es danach zeigt, meldet die separate Statusnachricht. Genau wie
`MqttDriver` (Spec §2) gilt ein Schaltbefehl erst als ausgeführt, wenn diese Bestätigung
eintrifft; ohne sie wirft `set_state` `DeviceUnavailableError`, statt einen erfundenen
Zustand zu protokollieren.

`apower` (gemessene Wirkleistung) landet direkt in `DeviceState.power_w` — die
Energie-/Kostenkarte (WP-029) rechnet dann mit echten statt aus `rated_power_w`
geschätzten Zahlen, ohne eigenen Code dafür.

Anlegen: `POST /devices` mit `driver_type=shelly`, `driver_config.topic_prefix` auf das
am Shelly konfigurierte Präfix. Ohne echtes Gerät: `driver_type=simulation` deckt
denselben Anwendungsfall (anlegen, schalten, in `/devices` sehen) ab — ein eigener
„Shelly-Simulationstreiber" wäre doppelte Arbeit, da der generische Simulationstreiber
bereits jedes Ein/Aus-Gerät ohne Hardware nachbildet.

### Shelly auf einer Cloud-Instanz (Workaround, WP-289 TODO)

**WP-263 wurde nur gegen den lokalen Hub geprüft**, wo `allow_anonymous true` die
Vorgabe ist (`docker/mosquitto/mosquitto.conf`). Eine Cloud-Instanz ist umgekehrt
gebaut: sobald `MQTT_PASSWORD` gesetzt ist, schaltet `docker/mosquitto/entrypoint.sh`
`allow_anonymous` global ab, und die ACL aus `backend/devices/mqtt_auth.py` kennt nur
zwei Kontoarten — den Dienst-Account der Backend-Brücke (`readwrite #`) und je einen
Node mit `grow/+/node/%u/#`. Eine Shelly mit ihrem eigenen Vokabular
(`{prefix}/rpc`, `{prefix}/status/switch:{n}`, `{prefix}/online`) passt in keins von
beiden.

**Symptom:** Am Shelly „TLS, keine Zugangsdaten" eingestellt — der TLS-Handshake
gelingt (er liegt unterhalb von MQTT-Login/ACL), aber der Broker weist den
`CONNECT` ohne Zugangsdaten zurück, weil auf einer Cloud-Instanz `allow_anonymous`
aus ist. Die Steckdose bleibt in `/devices` als nicht erreichbar stehen.

**Workaround, bis WP-289 einen eigenen, beschränkten Zugang für Fremdgeräte baut:**
die Shelly mit dem Dienst-Account der Instanz verbinden (`MQTT_USERNAME`/
`MQTT_PASSWORD` aus der `.env` der Instanz), nicht mit eigenen oder keinen
Zugangsdaten. **Das ist kein Endzustand:** dieser Account hat `readwrite #` und
könnte damit grundsätzlich auch die `grow/…`-Topics jedes Node derselben Instanz
lesen und beschreiben — genau die Klasse Problem, die ADR-0028 für Nodes bereits
gelöst hat, nur für Fremdgeräte noch nicht. Für eine einzelne, vom Betreiber selbst
verwaltete Steckdose auf der eigenen Instanz ist das vertretbar; für mehrere
Fremdgeräte oder eine Instanz mit mehreren Parteien nicht — dort auf WP-289 warten.

## Firmware (ESP32 Grow Node, WP-027)

`firmware/esp32/` ist ein eigenes PlatformIO-Projekt, kein Teil des Backend-Toolchains.
ADR-0014 begründet den Zuschnitt: `core/` ist reines, hardwareunabhängiges C++ (Fail-Safe-
Zustandsmaschine nach Spec §36/§37, lokaler Lichtplan, MQTT-Nutzlasten-Codec) und läuft ohne
Zielhardware; `src/` verdrahtet das mit echtem WiFi, MQTT und GPIOs und ist nur kompilierbar
geprüft.

### Native Tests

Laufen automatisch in `scripts/check.sh` (eigenes, gepinntes `gcc:13`-Image,
`firmware/esp32/Dockerfile.native`). Von Hand:

```bash
cd firmware/esp32
g++ -std=c++17 -Wall -Wextra -Werror -I. core/*.cpp test/native/*.cpp -o /tmp/gm_test \
  && /tmp/gm_test
```

### Hardware-Build (`esp32dev`)

**Nicht** Teil von `scripts/check.sh` — der ESP32-Toolchain-Download ist mehrere hundert MB
und bringt ohne Zielhardware keinen zusätzlichen Nachweis über den nativen Test hinaus
(ADR-0014). Trotzdem lohnt er sich vor jeder Änderung an `src/` oder `include/*.h.example`:
ein Kompilierfehler dort fällt sonst erst am echten Node auf.

```bash
cd firmware/esp32
cp include/secrets.h.example include/secrets.h
cp include/node_config.h.example include/node_config.h
# Werte in beiden Dateien anpassen — WLAN, Broker, Grow-/Node-ID, Aktor-Wiring.

docker run --rm -v "$(pwd)":/fw -v gm_pio_cache:/root/.platformio -w /fw python:3.12-slim \
  bash -c "pip install -q platformio && pio run -e esp32dev"
```

Erster Lauf lädt Toolchain, Framework und Bibliotheken (~5 Minuten); das Docker-Volume
`gm_pio_cache` hält sie für spätere Läufe vor. **Gemessen** am 2026-09-05 (WP-166a, beide
Wege gebaut): Flash 76,9 % ohne Kopfdateien (1 007 717 von 1 310 720 Byte) bzw. 77,0 % mit
Vorbelegung, RAM 14,8 %.

**Das ist deutlich mehr als die 60,8 % aus WP-027b, und der Grund ist eine Entscheidung, kein
Versehen:** TLS ist seit WP-166a zur Laufzeit umschaltbar, also wird `WiFiClientSecure`
unbedingt instanziiert und der TLS-Client mitgelinkt — vorher fiel er bei
`GM_MQTT_USE_TLS 0` beim Linken weg. Allein die mbedtls-/TLS-Symbole wiegen 86 KB (gemessen
per `nm --print-size`); die eigene Firmware-Logik macht 23 KB aus. Der Preis dafür ist, dass
ein Node ohne Neubau auf TLS umgestellt werden kann — für einen Node, der nie an einem
Entwicklerrechner hängt, war das vorher unerreichbar. **Die Kopffreiheit ist damit aber
kleiner geworden und gehört im Blick behalten:** das Partitionsschema gibt zwei
App-Partitionen zu je 1,31 MB, und OTA braucht beide.

Ein Betrieb am echten Node bleibt offen, bis F-004 eine Zielhardware benennt — dieser Build
prüft Kompilierbarkeit, keine Laufzeit.

### Auf echte Hardware flashen

**Der Container-Build oben kann nicht flashen.** Er übersetzt nur. Docker Desktop auf macOS
und Windows reicht keine USB-Geräte an einen Container durch; unter Linux ginge es mit
`--device`, aber der Weg lohnt die Sonderbehandlung nicht. Zum Flashen wird PlatformIO
lokal installiert.

macOS:

```bash
brew install platformio
```

Ohne Homebrew, und ebenso unter Linux:

```bash
python3 -m pip install --user platformio
```

Dann liegt `pio` unter `~/Library/Python/3.x/bin` (macOS) bzw. `~/.local/bin` (Linux) — bei
`command not found` fehlt dieses Verzeichnis in `PATH`.

Board anschliessen und prüfen, dass es erkannt wird:

```bash
pio device list
```

Erwartet wird ein Eintrag wie `/dev/cu.usbserial-0001` oder `/dev/cu.wchusbserial-0001`
(macOS) bzw. `/dev/ttyUSB0` (Linux). **Erscheint nichts**, liegt es fast immer an einem der
drei Punkte: ein reines Ladekabel ohne Datenadern, ein fehlender Treiber für den
USB-Seriell-Wandler, oder ein nicht eingestecktes Board. Die verbreiteten DevKits tragen
einen CH340; macOS ab 11 bringt den Treiber mit, ältere Versionen brauchen ihn extra.

```bash
cd firmware/esp32 && pio run -t upload && pio device monitor
```

`monitor_speed` steht in `platformio.ini` auf 115200 — die Konsole übernimmt das selbst.

**Bleibt der Upload bei `Failed to connect ... Wrong boot mode detected` stehen**, muss der
Node von Hand in den Bootmodus: `BOOT` gedrückt halten, kurz `EN` drücken, `BOOT` loslassen,
dann den Upload erneut starten. Manche Boards brauchen das, weil ihnen der
Auto-Reset-Kondensator fehlt.

Mit mehreren angeschlossenen Boards den Port ausdrücklich nennen, sonst erwischt PlatformIO
das falsche:

```bash
pio run -t upload --upload-port /dev/cu.usbserial-0001
```

### Einen Node über die serielle Leitung einrichten (WP-166a)

**Seit WP-166a steht die Konfiguration eines Nodes im NVS, nicht im Binary.** WLAN, Broker,
Kennungen, Sensoren, Aktoren, Kalibrierung und der OTA-Signierschlüssel werden zur Laufzeit
über die serielle Leitung gesetzt. `include/secrets.h` und `include/node_config.h` sind nur
noch **Vorbelegung für den Entwicklerweg** und beide optional — ohne sie baut die Firmware
trotzdem, und genau dieses Binary passt auf jeden Node. Das ist die Voraussetzung dafür, dass
der Hub generisch flashen kann (ADR-0024, WP-166b).

Was im NVS steht, gewinnt. Was dort fehlt, bleibt auf dem einkompilierten Wert.

Konsole öffnen (`pio device monitor`, 115200) und `HELP` senden:

```
HELP                    Übersicht
LIST                    alle Schlüssel mit Werten (Geheimnisse maskiert)
GET <key>               einen Wert lesen
SET <key> <value>       einen Wert setzen — der Wert reicht bis zum Zeilenende
UNSET <key>             auf leer setzen
CHECK                   Widersprüche (`!`) und was zum Betrieb fehlt (`?`)
SAVE                    ins NVS schreiben
ERASE                   NVS löschen (Werkszustand)
REBOOT                  neu starten
```

**Jede Antwortzeile beginnt mit `cfg> `.** Auf derselben Leitung laufen die Log-Ausgaben des
Nodes mit; ohne diese Kennzeichnung müsste der Hub raten, was Antwort ist und was
Messwertgeplauder. Antworten sind `cfg> OK …`, `cfg> ERR …`, `cfg> key=value` oder
`cfg> # …`.

Ein vollständiger Durchgang:

```
SET node.id node-zelt-a
SET node.grow 001
SET node.source canopy
SET wifi.ssid Grow 2G
SET wifi.password ein langes passwort
SET mqtt.host 192.168.1.50
SET mqtt.user motherplant
SET mqtt.password <das Broker-Passwort>
SET ota.public_key <public_key_hex aus GET /api/v1/firmware/signing-key>
SET sensor.dht.enabled 1
SET sensor.dht.pin 4
CHECK
SAVE
REBOOT
```

**Ein Klimasensor am I²C-Bus statt am Draht** (WP-220) — die M5Stack-Einheiten ENV II/III
tragen einen SHT3x, und der Atom Lite hat sie ohne Löten am Grove-Stecker:

```
SET sensor.sht.sda 26
SET sensor.sht.scl 32
SET sensor.sht.enabled 1
```

**Nicht zusammen mit `sensor.dht.enabled 1`:** beide melden `temperature` und `humidity`,
und in der Anlage gewinnt still einer von beiden. `CHECK` weist die Kombination ab.
Ausgerechnet GPIO26 ist als **Analog**eingang unbenutzbar (ADC2, belegt solange WLAN läuft)
— als I²C-Leitung ist er einwandfrei. Und dieselben zwei Pins sind die Vorgabe der Wägezelle;
am Grove-Stecker geht nur eines von beiden, und `CHECK` sagt das.

Die Schlüssel im Einzelnen zeigt `LIST`. Die Aktorkanäle sind indiziert und beginnen bei 0:
`actuator.0.id`, `.kind` (`relay` | `pwm` | `analog10v`), `.pin`, `.ledc`, `.roles`
(`exhaust`, `circulation`, `light`, `irrigation`, mehrere per Komma, `-` für keine).
`actuator.count` sagt, wie viele Kanäle gelten — **null ist gültig**, ein reiner Sensor-Node
(M5Stack Atom Lite am Grove-Stecker) hat keine Aktoren.

Fallen, die die Firmware selbst abfängt — jede davon sähe sonst nach defekter Hardware aus:

- **Ein Analogsensor an ADC2 wird abgewiesen.** `sensor.soil.pin` nimmt nur GPIO32–39; ADC2
  ist unbenutzbar, solange WLAN läuft.
- **Ein Aktor an GPIO34–39 wird abgewiesen.** Das sind reine Eingänge; ein Relais daran
  schaltet nie.
- **Ein doppelt vergebener ledc-Kanal wird abgewiesen.** Zwei Kanäle teilen sich sonst einen
  Tastgrad, und ein Gerät springt scheinbar von selbst um.
- **`SAVE` speichert keine widersprüchliche Konfiguration.** Sonst startet der Node neu,
  verhält sich falsch, und der Nächste sucht den Fehler in der Hardware.
- **Geheimnisse kommen nicht zurück.** `GET wifi.password` antwortet `<gesetzt>` bzw.
  `<leer>` — das Zurückschreiben lässt sich prüfen, ohne dass das Passwort über die Leitung
  wandert (Spec §58).

**Die Root-CA passt in eine Zeile.** Ein PEM hat Zeilenumbrüche, ein Zeilenprotokoll kennt
keine — bei `mqtt.ca` steht `\n` für einen Umbruch, und beim Lesen kommt es wieder maskiert
zurück. Ohne diese Ersatzschreibweise wäre die CA der einzige Wert, der sich seriell nicht
setzen liesse, und TLS bliebe an den Entwicklerweg gebunden:

```
SET mqtt.ca -----BEGIN CERTIFICATE-----\nMIIB…\n-----END CERTIFICATE-----\n
SET mqtt.tls 1
SET mqtt.port 8883
```

**Der Node sagt beim Start, was ihm fehlt.** Der Banner nennt zuerst die MAC (die Kennung,
mit der der Hub den Node vorab anlegt und wiedererkennt), danach die Konfiguration und danach
jede Lücke als `fehlt : …`. Ein Node ohne Konfiguration läuft trotzdem los — ein stummes
Board ist von einem defekten nicht zu unterscheiden (WP-160a).

**Ein alter `secrets.h`/`node_config.h` aus der Zeit vor WP-166a bricht den Build.** Die
Vorlagen haben sich geändert: `GM_FIRMWARE_PUBLIC_KEY` (65-Byte-Array) ist zu
`GM_FIRMWARE_PUBLIC_KEY_HEX` (130 Hex-Zeichen) geworden, die Aktortabelle zu
`GM_DEFAULT_ACTUATORS(X)`, und `GM_MQTT_CA_CERT` ist ein Makro statt einer Variablen. Beide
Kopien neu aus `*.example` ableiten.

### Zwei Build-Ziele, zwei Images je Version (WP-166b1)

`platformio.ini` kennt seit WP-166b1 zwei Ziele. `pio run` ohne `-e` baut beide:

| Env | Board | Rolle |
|---|---|---|
| `esp32dev` | ESP32 NodeMCU / DevKit | Aktor-Nodes — vier Kanäle an GPIO16/17/18/19 |
| `m5stack-atom` | M5Stack Atom Lite (ESP32-PICO-D4) | Sensor-Nodes — Grove-Stecker, kein Löten |

**Der Quellcode ist derselbe.** Seit WP-166a steht die Konfiguration im NVS, nicht im Binary;
die Envs unterscheiden sich in genau einer Zeile (`board`). Dass daraus trotzdem zwei Images
je Version werden, liegt an Bootloader und Partitionstabelle, nicht am Anwendungscode.

**Der Env-Name ist zugleich der `target` im Release-Katalog** und der `kind` eines Nodes. Wer
hier umbenennt, benennt um, welches Image ein Node angeboten bekommt.

**Am Grove-Stecker des Atom liegen GPIO26 und GPIO32** — und nur GPIO32 taugt für einen
Analogsensor. Die Firmware weist GPIO26 seit WP-166a ab (`SET sensor.soil.pin 26` → `ERR`),
statt es am Schreibtisch funktionieren und im Betrieb schweigen zu lassen.

### Ein Factory-Image bauen (WP-166b1)

**Das OTA-Image reicht für ein leeres Board nicht.** `firmware.bin` ist ein reines
Anwendungs-Image; es setzt voraus, dass Bootloader und Partitionstabelle schon im Flash
liegen. Ein fabrikneuer ESP32 hat beides nicht. Für die Erstinbetriebnahme wird ab Offset 0
geschrieben, und dafür müssen vier Teile in eine Datei:

```bash
cd firmware/esp32
B=.pio/build/esp32dev
BOOT=~/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin
esptool merge-bin --target-offset 0x0 -o factory-esp32dev.bin \
  0x1000  $B/bootloader.bin \
  0x8000  $B/partitions.bin \
  0xe000  $BOOT \
  0x10000 $B/firmware.bin
```

**`--target-offset 0x0` ist nicht optional.** Ohne das Argument beginnt die Datei beim
niedrigsten Eingabe-Offset (0x1000), und alles liegt um 4 KB verschoben — das Board bekäme
den Bootloader an die Stelle geschrieben, an der die Füllbytes stehen müssten. Der Katalog
weist so eine Datei mit genau dieser Begründung zurück.

**Ältere esptool-Versionen heissen die Befehle anders**: `esptool.py merge_bin` statt
`esptool merge-bin`. Ab 5.0 sind beide Schreibweisen noch da, aber als veraltet gemeldet.

So sieht das Ergebnis aus — am 2026-09-05 aus einem `esp32dev`-Build erzeugt und Byte für
Byte nachgesehen:

| Offset | Inhalt | erste Bytes |
|---|---|---|
| `0x00000` | Füllbytes | `ff ff ff ff` |
| `0x01000` | Bootloader | `e9 03 02 20` |
| `0x08000` | Partitionstabelle | `aa 50 01 02` |
| `0x0e000` | `boot_app0` | `01 00 00 00` |
| `0x10000` | die Anwendung | `e9 05 02 20` |

Gesamtgrösse 1 079 824 Byte (1,03 MB).

Registrieren — entweder gleich mit dem Release oder später nachgetragen:

```bash
curl -X POST localhost:8000/api/v1/firmware/releases \
  -F target=esp32dev -F version=1.5.0 \
  -F file=@firmware/esp32/.pio/build/esp32dev/firmware.bin \
  -F factory_file=@firmware/esp32/factory-esp32dev.bin
```

```bash
curl -X PUT localhost:8000/api/v1/firmware/releases/<id>/factory \
  -F file=@firmware/esp32/factory-esp32dev.bin
```

**Die beiden Dateien lassen sich verwechseln, und beide Richtungen sind teuer.** Sie heissen
`.bin`, sie tragen dasselbe Magic-Byte, und der Unterschied ist am Dateinamen nicht zu sehen:
ein Anwendungs-Image an Offset 0 überschreibt die Stelle des Bootloaders, ein Factory-Image
per OTA macht einen laufenden Node stumm. Der Katalog prüft darum **beide** Richtungen am
Inhalt und sagt in der Fehlermeldung, welche der beiden Dateien gemeint war.

Ein Release **ohne** Factory-Image bleibt gültig — es taugt für ein Update, nur nicht für ein
leeres Board. `GET /firmware/releases` sagt das je Release als `has_factory_image`.

### Eine Wägezelle anschliessen (WP-175, HX711)

**Der HX711 hängt nicht am ADC des ESP32.** Er bringt seinen eigenen 24-Bit-Wandler mit und
spricht über zwei gewöhnliche Digitalpins. Die ADC1-Regel des Feuchtesensors gilt hier also
**nicht** — dafür gelten zwei andere:

- **DOUT** braucht einen eingangsfähigen Pin. GPIO34–39 sind erlaubt.
- **SCK** braucht einen **ausgangsfähigen** Pin. GPIO34–39 sind hier **nicht** erlaubt: der
  Takt käme nie am HX711 an, und der liefert dann dauerhaft einen Anschlagwert — was wie
  eine defekte Zelle aussieht. Die Firmware weist das ab.

Vorgabe sind GPIO32 (DOUT) und GPIO26 (SCK) — die beiden Pins am Grove-Stecker des M5Stack
Atom Lite. Dort hängt ein HX711-Modul ohne Löten dran.

#### Vier Halbbrücken ergeben eine Brücke

**Der Bausatz aus vier 50-kg-Zellen besteht aus Halbbrücken, nicht aus Vollbrücken.** Eine
einzelne davon ist am HX711 nicht messbar: erst alle vier zusammen bilden die vier Arme einer
Wheatstone-Brücke, und daraus wird eine Waage bis rund 200 kg. Wer eine einzelne Zelle
anschliesst, bekommt einen driftenden Anschlagwert — und das sieht nach einer defekten Zelle
aus, nicht nach einem Verdrahtungsfehler. Die Firmware sagt es deshalb ausdrücklich:

```
Waage: Rohwert am Anschlag — sind alle vier Halbbruecken zu einer Vollbruecke
       verschaltet? Eine einzelne Zelle allein ist nicht messbar.
```

**Hier steht bewusst keine Tabelle mit Kabelfarben.** Die Farbcodes dieser Zellen
unterscheiden sich zwischen Anbietern und sogar zwischen Chargen; eine Tabelle, die für die
eigene Lieferung nicht stimmt, ist teurer als keine. Zwei verlässliche Wege:

1. **Die kleine Kombinationsplatine** aus dem Bausatz benutzen, falls eine dabei ist — die
   Beschriftung darauf gilt für genau diese Zellen.
2. **Mit dem Vielfachmessgerät identifizieren, bevor Spannung anliegt.** Jede Zelle hat drei
   Adern: zwischen den beiden äusseren misst man ungefähr den doppelten Widerstand wie von
   einer äusseren zur mittleren. Die mittlere ist der Abgriff.

An den HX711 gehen anschliessend vier Leitungen: **E+ / E−** (Speisung der Brücke) und
**A+ / A−** (Messspannung). Der Kanal A mit Verstärkung 128 ist der, den die Firmware liest
(25 Taktflanken).

#### Prüfen, bevor man einer Zahl glaubt

Nach dem Verdrahten die serielle Konsole öffnen (115200). Der Knoten gibt im Messtakt aus:

```
Waage: Rohwert 121340
```

**Drei Dinge müssen stimmen, und zusammen sind sie der ganze Test:**

- Der Wert liegt **nicht** am Anschlag (nicht bei ±8 388 607).
- Er ist ruhig — er schwankt um einige hundert Zähler, nicht um Zehntausende.
- Er **ändert sich deutlich**, wenn du auf die Zellen drückst, und geht zurück, wenn du
  loslässt.

Stimmt eines davon nicht, ist die Brücke unvollständig oder eine Ader vertauscht. Weiter zu
kalibrieren wäre an dieser Stelle vergeudete Zeit.

#### Tarieren und eichen

Zwei Werte, nicht zwei Stützstellen derselben Grösse wie beim Feuchtesensor: ein Nullpunkt
und ein Rohwert bei einem **bekannten** Gewicht.

```
SET sensor.weight.dout 32
SET sensor.weight.sck 26
SET sensor.weight.enabled 1
SET sensor.weight.raw_zero 120340      # leere Waage
SET sensor.weight.raw_known 320900     # mit 10 kg darauf
SET sensor.weight.known_kg 10
SAVE
```

In der Oberfläche geht dasselbe ohne Konsole: Firmware → Neuen Knoten einrichten → **„Leer
tarieren"** und **„Gewicht liegt auf"**.

**Ohne beide Werte veröffentlicht der Knoten nichts** — dieselbe Haltung wie beim
Feuchtesensor. Eine Zahl in Kilogramm sieht plausibel aus, auch wenn sie es nicht ist, und
genau deshalb ist Schweigen hier die ehrlichere Antwort.

Veröffentlicht wird unter dem Namen `weight`; das Backend kennt ihn als kanonischen
Sensortyp („Gewicht", kg, `core/seed.py`) und braucht keine Änderung. Ein Sensor dieses Typs
muss unter **Mehr → Hardware** angelegt sein, mit der Quelle passend zu `node.source`.

**Der Median statt des Mittelwerts** (`core/load_cell.h`): hält SCK länger als 60 µs high,
setzt sich der HX711 zurück und liefert Unsinn. Auf einem ESP32 mit laufendem WLAN passiert
das gelegentlich. Ein einzelner Ausreisser zieht einen Mittelwert mit, einen Median nicht —
`sensor.weight.samples` (Vorgabe 5) sagt, über wie viele Messungen.

### Einen Node über den Hub in Betrieb nehmen (WP-166b2)

**Der Hub flasht, nicht der Browser** (ADR-0024). Das Board kommt per USB an den Hub, die
API stösst den Vorgang an. Die Endpunkte liegen unter `/api/v1/provisioning`:

```bash
# 1. Was haengt am Hub? Chip und MAC — nie ein Geraetepfad.
curl localhost:8000/api/v1/provisioning/boards

# 2. Factory-Image schreiben (ab Offset 0, leeres Board).
curl -X POST localhost:8000/api/v1/provisioning/boards/<key>/flash \
  -H 'Content-Type: application/json' -d '{"release_id":"<id>"}'

# 3. Einrichten — der Hub setzt die Werte ueber das Zeilenprotokoll aus WP-166a.
curl -X POST localhost:8000/api/v1/provisioning/boards/<key>/provision \
  -H 'Content-Type: application/json' \
  -d '{"node_id":"node-zelt-a","name":"Zelt A",
       "values":{"mqtt.host":"192.168.1.50","node.grow":"001","node.source":"canopy",
                 "wifi.ssid":"Grow 2G","wifi.password":"…","sensor.dht.enabled":"1"}}'

# 4. Mitlesen, was das Board sagt.
curl "localhost:8000/api/v1/provisioning/boards/<key>/output?seconds=3"
```

**Den Signierschlüssel und die Broker-Zugangsdaten legt der Hub von sich aus dazu.** Das ist
der eigentliche Gewinn gegenüber der seriellen Konsole von Hand — und gerade der Schlüssel
ist der Wert, den man vergisst, bis Monate später ein Node als Einziger kein Update annimmt.

**`mqtt.host` muss mitgegeben werden.** Der Hub kennt seine eigene Adresse im LAN nicht
verlässlich: in der Vorgabe heisst der Broker `mqtt`, ein Docker-Netzwerkname, den kein ESP32
auflösen kann. Ihn zu raten hiesse, einen Node auszuliefern, der sich nie meldet und dabei
richtig konfiguriert aussieht. Der Endpunkt weist die Anfrage darum ab.

**Ein Image für das falsche Board wird verweigert.** Der Chip sagt, welches Ziel gemeint ist
(`ESP32-PICO-D4` → `m5stack-atom`, `ESP32-D0WD-V3` → `esp32dev`). Wo das nicht sicher ist,
wird **nicht geraten**: das Schreiben geht durch, und die Antwort sagt, dass nicht geprüft
werden konnte.

**„Eingerichtet" heisst nicht „angekommen".** `commissioning` bleibt `pending`, bis sich der
Node über MQTT meldet — die serielle Ausgabe sagt nur, dass er den Befehl verstanden hat. Ein
Flash-Vorgang ohne Rückmeldung lässt den Benutzer im Dunkeln, und genau dort bricht es ab.

#### Ohne Hardware: der Simulation Driver

Im `SIMULATION`-Modus (die Vorgabe einer frischen Installation) antwortet
`drivers/esp32_simulation.py`. Er stellt **zwei** Boards bereit — `sim-1-1` (ESP32-D0WD-V3,
Ziel `esp32dev`) und `sim-1-2` (ESP32-PICO-D4, Ziel `m5stack-atom`) —, nimmt ein Factory-Image
entgegen und spricht danach das Einrichtungsprotokoll. Damit ist der ganze Ablauf ohne ein
Board am Tisch durchspielbar und im Gate geprüft (Spec §49).

**Er ist ein Stellvertreter, keine zweite Wahrheit.** Verbindlich ist die Firmware. Was er
aber prüft, prüft er gleich: ein Analogsensor an ADC2 wird auch dort abgewiesen — liefe das
im Simulationsmodus durch, wäre die Simulation schlimmer als keine.

#### Was der Hub am Gerät braucht

Beides steht in `docker/`, und beides ist am 2026-09-05 mit zwei Boards gemessen:

- `device_cgroup_rules: ["c 188:* rmw", "c 166:* rmw"]` am `backend`-Dienst, neben der
  Kameraregel. 188 ist `ttyUSB` — **beide Boards landen dort**, das NodeMCU über `ch341`, der
  M5Stack Atom Lite über `ftdi_sio`. 166 (`ttyACM`) steht daneben für ESP32-S2/S3 mit nativem
  USB.
- `usermod -aG dialout motherplant` in `docker/Dockerfile.backend`. **Die cgroup-Regel allein
  genügt nicht:** die Gerätedatei gehört `root:dialout` mit `crw-rw----`, und das Backend
  läuft als `motherplant` (UID 10001). Der erste Testlauf des Vorabtests lief als root und
  hätte das verdeckt.

Die Gerätedatei legt sich der Hub selbst an (`os.mknod`), wie beim Kameratreiber — deshalb
braucht es keinen `devices:`-Eintrag mit festem Pfad, der nach einem Portwechsel ins Leere
zeigt.

### Signiertes Firmware-Rollout (WP-039b, ADR-0018)

Einmalig das Schlüsselpaar erzeugen (ECDSA, P-256) — bewusst getrennt von der TLS-CA:

```bash
scripts/firmware_key.sh
```

Ergebnis in `certs/` (gitignored, wie die TLS-CA): `firmware-signing.key` bleibt auf dem Hub,
`firmware-signing.pub` darf öffentlich bekannt sein. Der Docker-Compose-Stack bindet den
privaten Schlüssel bereits über `MOTHERPLANT_FIRMWARE_SIGNING_KEY=/certs/firmware-signing.key`
ein (dasselbe `../certs`-Volume wie bei MQTT-/Oberflächen-TLS) — nach dem Erzeugen reicht ein
Neustart des Backends.

Den öffentlichen Schlüssel in den Node bringen — seit WP-166a über die serielle Leitung,
nicht mehr durch einen Neubau. `public_key_hex` ist der rohe 65-Byte-Punkt als Hex, kein PEM:

```bash
curl localhost:8000/api/v1/firmware/signing-key
```

Auf der Node-Konsole (115200):

```
SET ota.public_key 04a1b2…
SAVE
```

**Ohne diesen Wert nimmt der Node kein einziges OTA-Update dieser Anlage an** — und lehnt es
mit genau dieser Begründung auf der Konsole ab, statt es kommentarlos zu verwerfen. Der
Schlüssel ist pro Anlage verschieden; ein generisch gebautes Binary kann ihn nicht
mitbringen. `CHECK` nennt ihn, solange er fehlt.

Ein Release registrieren (signiert automatisch) und ausrollen:

```bash
curl -X POST localhost:8000/api/v1/firmware/releases \
  -F target=esp32 -F version=1.5.0 \
  -F file=@firmware/esp32/.pio/build/esp32dev/firmware.bin

curl -X POST localhost:8000/api/v1/nodes/<node-id>/ota \
  -H 'Content-Type: application/json' \
  -d '{"release_id":"<id>","grow":"001","base_url":"http://<hub-ip>:8000"}'
```

`base_url` muss vom Node aus erreichbar sein — dieselbe Adresse wie bei `HOSTS=` für
`scripts/certs.sh`. Ohne konfigurierten Schlüssel lehnt `POST /firmware/releases` mit einer
503 ab, die genau auf `scripts/firmware_key.sh` verweist; das ist beabsichtigt, kein Fehler.

## Simulation

Die komplette Plattform läuft ohne Hardware (Spec §49).

```bash
# verfügbare Szenarien
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py

# ein Szenario fahren
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off

# zwei Szenarien vergleichen (Spec §42, §43)
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off \
    --compare predictive_ventilation

# Messwerte in die Datenbank schreiben (legt Grow #9000 an)
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off --ingest
```

Aufteilung: das physikalische Modell liegt in `backend/simulation/` — es ist Teil der
Laufzeit und wird mit typgeprüft und getestet. In `simulations/` liegen die
Szenariodateien (YAML) und eigenständige Skripte.

Ein neues Szenario ist eine YAML-Datei in `simulations/scenarios/`. Der Test
`test_all_bundled_scenarios_are_valid` lädt jede Datei — eine kaputte Datei fällt im
Testlauf auf, nicht beim Vorführen.

**Falle:** YAML 1.1 liest unquotiertes `on:` und `off:` als Booleans. Das
Lichtplan-Schema nimmt beide Formen an (`on:` und `lights_on:`), aber wer ein neues
Schema mit solchen Schlüsseln baut, muss daran denken.

## Lasttest

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/load_telemetry.py
```

Erzeugt 24 h Telemetrie für 100 Sensoren im 10-Sekunden-Takt (864 000 Messwerte),
aktualisiert die Aggregate und misst die Chart-Abfragen. Räumt anschließend auf
(`LOAD_KEEP=1` lässt die Daten stehen). Referenzwerte auf einem Mac mit Docker,
arm64:

| Kennzahl | Wert |
|----------|------|
| Schreibrate | ~28 000 Zeilen/s |
| Aggregate aktualisieren (864 k Zeilen) | ~3,7 s |
| Chart 1 h (raw, 356 Punkte) | ~10 ms |
| Chart 24 h (`measurement_5m`, 288 Punkte) | ~3 ms |
| Chart 30 d (`measurement_1h`, 13 Punkte) | ~1 ms |
| Dashboard, 100 aktuelle Werte | ~5 ms |
| Hypertable-Größe, unkomprimiert | 247 MB |

Kompression greift laut Policy erst nach sieben Tagen — die 247 MB sind der
unkomprimierte Fall.

## Projektstruktur des Backends

Quell-Wurzel ist `/app`, also `backend/`. Importe sind entsprechend absolut ab
Paketname: `from core.config import get_settings`.

| Paket | Inhalt |
|-------|--------|
| `core` | Konfiguration, Logging, Zeit, Event-Bus, Datenbank, Fehler, Seed |
| `api` | HTTP/WebSocket, Schemas, Fehlerabbildung — keine Geschaeftslogik |
| `grow` | Grow, Zonen, Phasen, Profile, Events |
| `sensors` | Sensor-Typen, Messwerte, abgeleitete Kennzahlen |
| `devices` | Nodes, Geraete, Zustaende, Treiber-Registry |
| `automation` | Regeln, PID, Safety, Audit Log, Alerts |
| `drivers` (Repo-Wurzel) | Gerätetreiber — der einzige Ort mit gerätespezifischem Code |
| `analytics` | Aggregation, Anomalien, Reports |
| `ai` | Insights, Prognose, Digital Twin, Empfehlungen, Acknowledgement |

## Wichtige Konventionen

- **Kein `datetime.now()`** im Anwendungscode. Zeit kommt aus `core.clock.Clock` —
  sonst sind Zeitraffer (§49) und Cooldown-Tests (§18) nicht moeglich.
- **Keine Zielwerte im Code.** Sie stehen in Grow Profiles und Phasen (§12, §13).
- **Kein Geraetezugriff ausserhalb der Treiber** und kein Schaltvorgang ausserhalb
  des Actuation Gateway (ADR-0003, ADR-0004).
- **Sensor- und Geraetearten sind Daten**, keine Enums — neue Typen kommen per
  Plugin dazu (§7, §60).

## Entwurf der Oberfläche

Diese Regeln entstanden in WP-075 an `/setup` und gelten seit WP-076 für **alle**
Ansichten. Sie stehen hier einmal zentral, damit die nächste Seite sie nicht neu erfindet.
Die Farb- und Typografie-Vorgaben sind davon unberührt — die kommen aus dem
Entwurfsdokument, auf das sich WP-061 bezieht, und stehen als Tokens in
`frontend/app/globals.css`.

### 1. Eine Inhaltsspalte, kein `auto-fit`-Raster

`<div className="page-col">` ist die Vorgabe: eine Spalte, feste Maximalbreite (720px),
gemeinsamer Abstand über `gap`. **Keine handgesetzten `marginBottom` an Karten** — der
Container setzt den Abstand, sonst gibt es zwei Wahrheiten darüber, wie weit zwei Karten
auseinanderstehen.

`page-col wide` hebt die Maximalbreite auf. Das ist **kein Freibrief**, sondern für
Inhalte, die die Breite tatsächlich tragen: Tabellen, Diagramme, Bildergalerien.

Warum kein Raster: `repeat(auto-fit, …)` stellt Karten unterschiedlicher Höhe in Spalten,
die verschieden schnell enden. Das erzeugt zerrissene Kanten und grosse Freiflächen — der
Auslöser für WP-075. Der Platz rechts neben einer Inhaltsspalte ist nicht verschenkt; er
ist der Grund, warum die Seite ruhig wirkt.

**Ausnahme Dashboard:** `/` behält sein zweispaltiges Raster aus WP-055 samt
`card span2`. Es ist ein Statusbild, kein Formularstapel — dort ist Nebeneinander die
Aussage. Wer das angleicht, macht es schlechter.

### 2. Lange Listen verlängern die Seite nicht

`<ul className="rows capped">` gibt einer Liste ab acht Einträgen einen eigenen
Scrollbereich mit sichtbarem Rahmen (Konstante `LISTE_GEDECKELT_AB`). Der Rahmen gehört
dazu: ohne ihn sieht eine abgeschnittene Liste aus wie eine vollständige.

**Wo es nicht nötig ist, bleibt es weg** — geprüft in WP-076: Protokoll (serverseitig auf
50 Einträge begrenzt), Alerts (standardmässig nur offene) und Automationsregeln
(naturgemäss kurz) brauchen es nicht. Zu beobachten: Alerts **mit** Historie ist der
einzige unbegrenzte Fall.

### 3. Was nicht geht, steht gesperrt da — es fehlt nicht

`<Voraussetzung erfuellt={…} titel=… grund=… ziel=…>` zeigt statt der Karte ihren Titel,
den Grund im Klartext und den Weg dorthin, wo sich die Voraussetzung erfüllen lässt
(`card locked`, gestrichelter Rand).

Ausblenden wäre einfacher und ist falsch: Wer die Karte nicht sieht, sucht eine Funktion,
die scheinbar fehlt. Das Projekt hat diese Lektion in WP-060 bezahlt, als die Oberfläche
Karten bei einem Ladefehler wortlos ausblendete.

Bislang nur auf `/setup` gebraucht — dort gibt es echte Reihenfolgen (Sicherheitsgrenzen
brauchen einen Sensor, ein Lichtplan eine Phase). Auf den Anzeigeseiten gibt es keine
solchen Abhängigkeiten.

### 4. Reiter nur, wo eine Seite mehrere Aufgaben hat

`.tabs` / `.tab` teilt eine Seite in Bereiche, von denen einer zur Zeit sichtbar ist; die
Wahl liegt in `localStorage`, nicht in der Adresse (wie die Grow-Auswahl).

**In WP-076 geprüft: `/setup` ist die einzige solche Seite.** Sie erledigt drei getrennte
Aufgaben — Erstinbetriebnahme, laufende Pflege, Verwaltung. Alle übrigen Ansichten haben
genau eine Aufgabe; Reiter wären dort Verpackung ohne Inhalt. Wer eine neue Seite baut,
fragt zuerst, ob sie wirklich mehrere Aufgaben hat, bevor er Reiter einbaut.

### 5. Anlegen liegt unter der Liste

Eine Ressource bekommt **eine** Karte: oben, was da ist; darunter
`<details className="adder">` mit dem Anlegen-Formular. Vorher waren „Sensor anlegen" und
„Sensoren verwalten" getrennte Karten, und die zweite sagte meistens nur, dass sie leer
ist — drei solcher Platzhalter standen auf `/setup`.

### 6. Ein Titelmass für alle Ansichten

`--page-title-size` (34px) gilt überall. Vorher gab es drei Werte — 44px auf dem
Dashboard, 32px auf den meisten Seiten, 26px auf Assistent, Digital Twin, Firmware und
Optimierung. Beim Wechsel zwischen zwei Menüpunkten sprang die Überschrift, und das liest
sich wie zwei verschiedene Anwendungen.

## Kapazitiven Substratfeuchte-Sensor anschliessen (WP-160)

### Verkabelung

Der Sensor hat drei Adern. Am ESP32-DevKit (30 Pins, USB links, Beschriftung nach oben):

| Sensor | Farbe | ESP32-Pin | Lage |
|---|---|---|---|
| VCC | rot | `3V3` | untere Reihe, 1. von links |
| GND | schwarz | `GND` | untere Reihe, 2. von links |
| AOUT | gelb | `D34` | obere Reihe, 4. von **rechts** |

Obere Reihe von rechts gezählt: `EN` (1), `VP` (2), `VN` (3), **`D34`** (4).

**Der Analogpin muss an ADC1 liegen — GPIO32 bis GPIO39.** ADC2 ist nicht benutzbar,
solange WLAN läuft; der ESP32 belegt ihn dann selbst. Ein Sensor an GPIO2, GPIO4 oder
GPIO25–27 funktioniert am Schreibtisch und schweigt im Betrieb, und das sieht nicht nach
einem Verdrahtungsfehler aus. GPIO34–39 sind zusätzlich reine Eingänge ohne interne
Pull-ups.

**3V3, nicht VIN.** An 5 V liefert der Sensor trocken bis etwa 3,0 V, und dort ist der
ESP32-ADC bereits deutlich nichtlinear. An 3,3 V liegt der Bereich etwa 1,2–2,4 V.

**`EN` ist der gefährliche Nachbar** von `D34`: kein GPIO, sondern Reset. Ein Sensor dort
lässt den Node dauernd neu starten oder gar nicht anlaufen.

### Konfigurieren

```bash
cp firmware/esp32/include/node_config.h.example firmware/esp32/include/node_config.h
cp firmware/esp32/include/secrets.h.example firmware/esp32/include/secrets.h
```

Seit WP-166a geht das auch **ohne Neubau** über die serielle Leitung (siehe „Einen Node über
die serielle Leitung einrichten"):

```
SET node.id node-zelt-a
SET sensor.soil.pin 34
SET sensor.soil.enabled 1
SET sensor.dht.enabled 0
SAVE
REBOOT
```

Als Vorbelegung in `node_config.h`:

- `GM_NODE_ID` — **muss sich von jedem anderen Node unterscheiden.** Zwei Nodes unter
  derselben ID veröffentlichen auf dieselben Topics und überschreiben sich gegenseitig,
  ohne Fehlermeldung.
- `GM_SOIL_ENABLED 1`, `GM_SOIL_PIN 34`
- `GM_DHT_ENABLED 0`, wenn an diesem Node kein DHT22 hängt

### Kalibrieren

Die Kalibrierung gehört zum **einzelnen Sensor**, nicht zum Typ: zwei Platinen derselben
Charge liegen um mehrere hundert Zähler auseinander. Deshalb stehen in der Vorlage zwei
gleiche Werte — ein unkalibrierter Node veröffentlicht nichts, statt eine erfundene Zahl zu
senden.

```bash
cd firmware/esp32 && pio run -t upload && pio device monitor
```

Der Node gibt im Messtakt `Substratfeuchte: Rohwert <n>` aus. Zwei Werte ablesen:

1. **Sensor trocken an der Luft** → `sensor.soil.raw_dry` (typisch um 3000)
2. **Sensor bis zur Markierung ins Wasser** → `sensor.soil.raw_wet` (typisch um 1300)

**Nur bis zur Linie eintauchen.** Die Elektronik am oberen Ende muss trocken bleiben.

Seit WP-166a **ohne Neubau**, in derselben Konsole, in der der Rohwert gerade läuft:

```
SET sensor.soil.raw_dry 3012
SET sensor.soil.raw_wet 1287
SAVE
```

Die Prozentzahl erscheint ab der nächsten Messung, ohne Neustart. Der Rohwert ist beim kapazitiven
Sensor **umgekehrt**: trocken hoch, nass niedrig. Das ist richtig so — die Umrechnung nimmt
beide Stützstellen und rechnet die Richtung selbst aus.

### Wenn keine Prozentzahl erscheint

Die serielle Konsole sagt, welcher der beiden Fälle vorliegt:

- `Rohwert am Anschlag — Verdrahtung pruefen` → Rohwert 0 oder 4095. Ein echter Sensor
  erreicht keinen Anschlag; das ist ein offener Eingang (AOUT nicht gesteckt), ein
  Kurzschluss, oder ein ADC2-Pin bei laufendem WLAN.
- `keine Kalibrierung` → `sensor.soil.raw_dry` und `sensor.soil.raw_wet` sind noch gleich.

### Im Backend anlegen

Unter **Mehr → Hardware** einen Sensor vom Typ `substrate_moisture` anlegen, Quelle passend
zu `node.source` (`GM_SENSOR_SOURCE` als Vorbelegung). Der Node braucht ausserdem sein Node-Token, sonst weist das Backend
die Messwerte ab (ADR-0008).

### Ohne Hardware

Der Simulator erzeugt `substrate_moisture` vollständig, mit Giess- und Verdunstungsmodell
(`backend/simulation/model.py`). Die Oberfläche und die Auswertung lassen sich also ohne
Sensor entwickeln und prüfen (Spec §49).
