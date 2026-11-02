# Code-Review — Vollständige Durchsicht

Stand: 2026-09-01 · Basis-Commit: 33b261c · Prüfer: Principal-Engineer-Review über das
gesamte Repository (Backend, Treiber, Firmware-Kern, Oberfläche, Doku).

Diese Datei ist das Ergebnis von **Phase 1** (Befunde). Was daraus umgesetzt wurde, steht
in `docs/CHANGELOG.md` und im Journal.

---

## Eine Vorbemerkung zum Maßstab

Der Auftrag war ein Review gegen den Maßstab „produktive Multi-Tenant-SaaS-Plattform".
**Dieses Projekt ist keine.** Es gibt im ganzen Backend kein `tenant_id`, keine
Organisation, keinen Workspace — und das ist keine Lücke, sondern die Entscheidung aus
Spec §1: eine Anlage, die im eigenen Netz steht, mit einer Handvoll benannter Benutzer und
vier Rollen. Ein Befund „Mandantentrennung wird nicht strukturell erzwungen" wäre hier
erfunden.

Was an die Stelle der Mandantengrenze tritt, ist die **Rollengrenze** — namentlich die
Linie zwischen `operator` (darf schalten) und `admin` (darf die Grenzen verschieben,
innerhalb derer geschaltet wird). Diese Linie ist in `api/auth_guard.py` selbst als „die
wichtigste Zeile dieser Tabelle" bezeichnet. Sie wird darum in diesem Review mit derselben
Strenge geprüft wie sonst eine Mandantengrenze — und genau dort liegen die schwersten
Befunde.

Zweite Vorbemerkung: **die Anmeldepflicht ist standardmäßig aus** (`require_auth = false`,
`core/config.py:99`, begründet mit §57). Ohne sie ist die API vollständig offen, und das
ist so gewollt und dokumentiert. Alle Befunde unten gelten für die **eingeschaltete**
Anmeldepflicht — also für genau die Konfiguration, in der jemand die Anlage über das
Heimnetz hinaus erreichbar macht.

---

## Executive Summary

Die Codebasis ist handwerklich weit über dem Durchschnitt. `ruff`, `ruff format` und
`mypy --strict` laufen über 265 Dateien ohne einen einzigen Befund, es gibt kein einziges
`TODO`/`FIXME`/`HACK` im ganzen Repo, jede nichtoffensichtliche Entscheidung ist an Ort und
Stelle begründet, externe Aufrufe haben durchweg Timeouts, und die Architektur (ein
Schaltpfad, Safety davor, AI ohne Hardwarezugang) ist nicht nur beschrieben, sondern
durchgehalten. Der Testbestand ist mit 28 900 Zeilen fast so groß wie der Produktivcode.

Die drei größten Risiken liegen **alle drei in der Anmelde- und Rollenprüfung**, und alle
drei entstehen nicht aus Nachlässigkeit, sondern daraus, dass die Prüfung an **Pfad-Präfixen
über einer Middleware** hängt, während die Endpunkte an anderer Stelle definiert werden: der
Router hängt zweimal in der App (einmal ohne Präfix, wo keine Regel greift), die
Ausnahmeliste öffnet die Node-**Verwaltung** statt des Ingest-Pfads, und der WebSocket
läuft an der Middleware vorbei, weil Starlette nur HTTP-Scopes durchreicht.

Die drei größten Hebel: (1) die Rollenprüfung von Pfad-Präfixen auf Endpunkt-Abhängigkeiten
umstellen, damit sie nicht davon abhängt, wie eine URL geschrieben ist; (2) den
Sitzungs-Lookup indizierbar machen — heute kostet **jede** Anfrage einen Scan über alle
offenen Sitzungen plus einen Schreib-Commit; (3) den fehlenden Index `(grow_id, time)` auf
`measurement`, ohne den jede Schalthandlung ein `max()` über die gesamte Messreihe des Grows
rechnet.

---

## 1. Bestandsaufnahme

### Stack & Laufzeit

| | |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2 |
| Datenbank | PostgreSQL + TimescaleDB (Hypertables, Continuous Aggregates) |
| Broker | Mosquitto (MQTT, optional TLS) |
| Frontend | Next.js 16.3.3, React 19, TypeScript 5.7 — **keine** weiteren Laufzeit-Abhängigkeiten |
| Firmware | ESP32 / PlatformIO; `core/` hardwareunabhängig und nativ testbar |
| Betrieb | Docker Compose, Referenz-Hardware Raspberry Pi 4/5, modularer Monolith |
| Qualitätsgate | `scripts/check.sh` — ruff, ruff format, mypy strict, pytest, Frontend-Typecheck/Lint/Format, native Firmware-Tests |

Umfang: 37 632 Zeilen Backend (ohne Tests), 28 892 Zeilen Tests, 9 673 Zeilen Frontend,
23 Migrationen, 19 ADRs.

### Modulkarte

Die Schichtung aus `docs/ARCHITECTURE.md` ist im Code wiederzufinden — nicht nur als
Ordnername. `api/` enthält Schemas und Endpunkte, die Fachlogik liegt in `automation`,
`sensors`, `analytics`, `ai`, `media`. Gerätespezifischer Code liegt ausschließlich in
`drivers/`. Querverbindungen laufen über `core/events.EventBus`, nicht über Direktimporte.

Die zentrale Regel — **genau ein Codepfad schaltet Aktoren**
(`automation.gateway.ActuationGateway.apply()`, hinter `automation.safety.SafetyPolicy`) —
hält. Ich habe alle Aufrufe von `driver.set_state` gesucht: außerhalb des Gateways gibt es
sie nicht. Die AI-Schicht hat keinen Weg zur Hardware; `propose_device_change` endet in
einer `Recommendation`.

### Datenmodell

Eine Datenbank für alles (ADR-0002). Kern: `grow` / `zone` / `grow_phase`, `sensor` /
`sensor_type` / `measurement` (Hypertable) / `derived_metric`, `node` / `device` /
`device_state` / `device_output`, `automation` / `audit_entry` / `alert`, `image` /
`image_observation`, `app_user` / `app_session`, `cost_entry`, `firmware_release`.

`measurement` ist bewusst denormalisiert (`sensor_type_id`, `unit` liegen an der Zeile),
damit Charts und Exporte keinen Join brauchen — eine gute Entscheidung, begründet am Modell.

### Ein- und Ausgänge

Rund 130 HTTP-Endpunkte unter `/api/v1`, ein WebSocket (`/api/v1/ws`), MQTT-Ingest über
`devices/telemetry.MqttTelemetryBridge`, Home-Assistant-Discovery, sechs
Hintergrundschleifen (Automation 10 s, Alerts 20 s, Device-Health 30 s, Effekt 60 s,
Insight 600 s, Bildaufbewahrung 6 h) plus Kamera- und Backup-Scheduler.

### Hot Paths

1. `sensors.ingest.IngestService.ingest` — jeder Messwert jedes Nodes
2. `automation.scheduler.run_once` → `RuleEngine.collect_state` → `ActuationGateway.apply` — alle 10 s
3. `api.auth_guard.AuthGuardMiddleware.dispatch` → `auth.service.resolve` — **jede** Anfrage
4. `GET /grows/{id}/dashboard` — die Oberfläche fragt im Sekundentakt
5. `alerts.engine.evaluate_all` — alle 20 s
6. `sensors.metrics.DerivedMetricsEngine.compute_now` — in 2, 4 und 5 enthalten
7. `GET /measurements/series` und `/metrics/series` — Charts
8. `EventBus.publish` — von 1, 2 und 5 aus, je Messwert zweimal

### Bekannte Schulden

Keine. Kein `TODO`, kein `FIXME`, kein `HACK`, kein auskommentierter Code, kein
deaktivierter Test, keine `@ts-ignore`. Die sieben `eslint-disable` im Frontend sind
allesamt `@next/next/no-img-element` an Stellen, die bewusst ein `<img>` benutzen, jeweils
mit Begründung. Das ist selten und verdient, gesagt zu werden.

---

## 2. Konzeptionelle Kohärenz

Geprüft: Fehlerbehandlung, Validierung, Auth-Prüfung, Logging, Konfiguration, Datenzugriff,
Serialisierung, Nebenläufigkeit, Zeit, Geld, ID-Erzeugung, Paginierung, Sortierung.

| Aspekt | Muster | Urteil |
|---|---|---|
| Fehlerformat | `core.errors.AutoFlowerError` mit stabilem `code` + Handler in `main.py` | **ein** Muster … |
| … aber | Endpunkte werfen daneben direkt `HTTPException` mit `detail` | **zwei** Formate am Draht (Befund P2-6) |
| Validierung | Pydantic an der Systemgrenze, `extra="forbid"` durchgängig | konsistent |
| Auth | eine Middleware, Pfad-Präfixe | konsistent gedacht, in der Ausführung gebrochen (P0-1..3) |
| Logging | `core.logging`, strukturiert, Korrelations-ID | konsistent; WS ausgenommen (P0-3) |
| Konfiguration | eine `Settings`-Klasse, keine Modul-Globals, nichts hardcodiert | vorbildlich |
| Datenzugriff | SQLAlchemy 2.0 `select()` überall; keine rohen Strings außer `to_regclass` | konsistent |
| Zeit | `Clock`-Protokoll, injiziert, Zeitzone aus Settings, Tagesgrenzen in Ortszeit | vorbildlich |
| Geld | `float` (P2-2) | ein Muster, aber das falsche |
| Paginierung | `limit`/`offset` (Audit, Events) bzw. reines `limit` | Offset auf wachsender Tabelle (P2-1) |
| Nebenläufigkeit | alles sequenziell, auch wo es nicht müsste | ein Muster, an drei Stellen zu teuer |

**Schichtentreue:** keine Verletzung gefunden. Kein SQL im Endpunkt außerhalb der API-Schicht,
keine HTTP-Statuscodes in der Domäne (die Fehlerklassen tragen `status_code`, aber die
Übersetzung passiert im Handler), keine Framework-Typen im Domänenmodell.

**Duplikation von Wissen:** eine Stelle, und sie ist ein Befund — die Rollenregeln stehen
in `auth_guard.RULES` *und* teilweise noch einmal in den Endpunkten (`_require_owner` in
`api/v1/auth.py:296`, `require_admin` in `api/deps.py:97`). Das ist hier ausdrücklich
Absicht („damit es auch ohne Anmeldepflicht gilt") und rettet in P0-1 tatsächlich die
Benutzerverwaltung. Aber es rettet nur, was doppelt geprüft wird — und `/safety` ist es
nicht.

---

## 3. Befunde

### [P0] Der ganze API-Router hängt ein zweites Mal ohne Präfix — dort gilt keine einzige Rollenregel

**Kategorie:** Sicherheit
**Ort:** `backend/api/main.py:363` und `:366`; `backend/api/auth_guard.py:66` (`RULES`),
`:224` (`_needed_role`)

**Problem:** `api_router` wird zweimal eingehängt: einmal unter `/api/v1`, einmal ohne
Präfix. Der Kommentar nennt als Grund, dass Container-Healthchecks `/health` dort erwarten
— eingehängt wird aber der komplette Router mit allen ~130 Endpunkten. Sämtliche Einträge in
`RULES` sind auf `/api/v1/...` formuliert und greifen unter der zweiten Adresse nie.

**Beweis:** `_needed_role("PUT", "/api/v1/safety/grow-1")` durchläuft die Tabelle, trifft
`("/api/v1/safety", Role.ADMIN)` und gibt `admin` zurück.
`_needed_role("PUT", "/safety/grow-1")` trifft keine Zeile und fällt auf die Grobregel
`return Role.OPERATOR` (`auth_guard.py:239`). Derselbe Endpunkt, dieselbe Wirkung, fünf
Zeichen weniger in der URL, eine Rollenstufe weniger verlangt.

**Auswirkung:** Ein `operator` kann über die präfixlose Adresse die Sicherheitsgrenzen eines
Grows überschreiben (`PUT /safety/{id}` — `api/v1/safety.py:100` prüft nichts selbst),
Geräte und Sensoren umkonfigurieren, Kameras und Automationen ändern, Profile anwenden.
Genau die Trennung, die `auth_guard.py:98` als „die wichtigste Zeile dieser Tabelle"
bezeichnet — „wer Geräte schalten darf, darf nicht die Grenzen verschieben, innerhalb
derer geschaltet wird" —, ist mit einer verkürzten URL aufgehoben. Bei einer Anlage, die
Lampen, Heizung und Pumpen schaltet, ist die Sicherheitsgrenze das letzte, was zwischen
einer falschen Zahl und einem Schaden steht.

**Nicht betroffen:** `/auth/users`. Diese Endpunkte prüfen zusätzlich im Code
(`_require_owner`). Das ist der Beleg dafür, dass die doppelte Prüfung dort richtig war —
und dafür, dass sie überall dort fehlt, wo sie nicht steht.

**Fix:** Nur `/health` zusätzlich ohne Präfix einhängen, nicht den ganzen Router. Zusätzlich
die Rollenprüfung von „Präfix der URL" auf „Abhängigkeit am Endpunkt" umstellen, damit sie
nicht mehr davon abhängen kann, unter welchem Pfad ein Router hängt.
**Aufwand:** S · **Risiko:** niedrig

---

### [P0] `OPEN_PREFIXES` öffnet die Node-**Verwaltung**, nicht den Ingest-Pfad

**Kategorie:** Sicherheit
**Ort:** `backend/api/auth_guard.py:57`; `backend/api/v1/nodes.py:141`, `:167`, `:209`,
`:83`; `backend/api/v1/measurements.py:20`, `:23`

**Problem:** `OPEN_PREFIXES = ("/api/v1/nodes/",)` nimmt jeden Pfad unterhalb von `/nodes/`
von der Sitzungspflicht aus. Die Begründung im Docstring lautet, ein Sensorknoten habe kein
Cookie und lege stattdessen ein Token vor (ADR-0008). Unter `/nodes/` liegt aber kein
Ingest-Endpunkt, sondern die Verwaltung:

* `POST /api/v1/nodes/{node_id}/token` — erzeugt ein Node-Token und **gibt es im Klartext
  zurück**. Die Funktion (`nodes.py:147`) hat keine `NodeDep`, keine Rollenprüfung, gar
  nichts.
* `DELETE /api/v1/nodes/{node_id}/token` — entzieht einem Node den Zugang.
* `POST /api/v1/nodes/{node_id}/ota` — stößt ein Firmware-Update an, mit einer vom Aufrufer
  gelieferten `base_url`.
* `GET /api/v1/nodes/{node_id}` — Node-Details.

Der tatsächliche Ingest-Pfad ist `POST /api/v1/measurements` (`measurements.py:23`, mit
`NodeDep`) und steht **nicht** in der Ausnahmeliste.

**Beweis:** `AuthGuardMiddleware._open("/api/v1/nodes/n-1/token")` ist `True`
(`path.startswith(OPEN_PREFIXES)`), also `return await call_next(request)` vor jeder
Rollenprüfung. `_open("/api/v1/measurements")` ist `False`, und `_needed_role("POST",
"/api/v1/measurements")` gibt `operator` zurück — ein Node ohne Cookie bekommt dort 401.

**Auswirkung:** Zwei Richtungen, beide falsch.
*Nach außen:* Wer den Port erreicht, erzeugt sich ohne jede Anmeldung ein gültiges
Node-Token und speist danach beliebige Messwerte ein. Messwerte sind die Eingabe der
Regelung **und** der Safety Policy (`SafetyContext.temperature/humidity`) — eine gefälschte
Temperatur ist ein Weg, eine Heizung laufen zu lassen. Ebenso lässt sich ein Node
stilllegen (Token löschen) oder ein OTA anstoßen. Der OTA-Fall ist durch die
Firmware-Signierung (ADR-0018) auf Ausfall/Downgrade begrenzt, nicht auf fremden Code.
*Nach innen:* Mit eingeschalteter Anmeldepflicht funktioniert der Ingest über HTTP gar
nicht mehr — der dokumentierte Fall „zwei Authentifizierungsarten für zwei Arten von
Aufrufern, und beide gelten" ist für die HTTP-Einspeisung nicht erfüllt.

**Fix:** `OPEN_PREFIXES` durch den tatsächlichen Ingest-Pfad ersetzen
(`/api/v1/measurements`, geschützt durch `require_node`), und die Node-Verwaltung unter die
bestehende `admin`-Regel stellen.
**Aufwand:** S · **Risiko:** niedrig

---

### [P0] Der WebSocket läuft an der Anmeldepflicht vorbei

**Kategorie:** Sicherheit
**Ort:** `backend/api/main.py:344` (`AuthGuardMiddleware`), `:353`, `:355`;
`backend/api/v1/realtime.py:142`

**Problem:** Alle drei Middlewares erben von `starlette.middleware.base.BaseHTTPMiddleware`.
Diese reicht jeden Scope, dessen `type` nicht `"http"` ist, unverändert an die Anwendung
weiter. Ein WebSocket-Handshake ist `type == "websocket"`. Damit läuft für `/api/v1/ws`
weder die Sitzungsprüfung noch das Zugriffsprotokoll noch die Korrelations-ID. Der Handler
selbst prüft nichts: `await websocket.accept()` ist die erste Zeile.

**Beweis:** `realtime()` nimmt `context` und `grow_id` entgegen, sonst nichts — keine
`CurrentUser`, kein `request.state.user`, keine Rollenprüfung. Und die Middleware kann sie
nicht nachholen, weil sie den Scope nie sieht.

**Auswirkung:** Wer den Port erreicht, bekommt ohne Anmeldung den vollständigen
Ereignisstrom: jeden Messwert, jeden Alarm mit Text, jede Schalthandlung samt Audit-ID,
Gerätezustände, Node-Ausfälle. Das ist praktisch der gesamte Zustand der Anlage in
Echtzeit. Zusätzlich taucht die Verbindung in keinem Zugriffsprotokoll auf — §56 („nichts
still") ist für diesen Weg nicht erfüllt.

**Fix:** Sitzung im Endpunkt selbst prüfen, **vor** `accept()`, und mit
`websocket.close(code=1008)` ablehnen. Die Prüfung gehört in eine Funktion, die sich
`auth_guard` und der WS-Endpunkt teilen — sonst gibt es wieder zwei Antworten auf dieselbe
Frage.
**Aufwand:** S · **Risiko:** niedrig

---

### [P1] Die Regel für den Schaltpfad trifft nie — ein `operator` kann kein Gerät schalten

**Kategorie:** Korrektheit
**Ort:** `backend/api/auth_guard.py:78`; `backend/api/v1/devices.py:515`;
`backend/tests/test_auth.py:555`

**Problem:** Die Tabelle enthält `("/api/v1/devices/actuate", Role.OPERATOR)`, mit dem
ausdrücklichen Kommentar, diese Zeile stehe vor `/api/v1/devices`, weil „`/devices/x/actuate`
Bedienung ist, `/devices` Konfiguration". Der Endpunkt ist aber
`POST /devices/{device_id}/actuate` — die Geräte-ID steht **zwischen** den beiden Segmenten.
`"/api/v1/devices/exhaust-main/actuate".startswith("/api/v1/devices/actuate")` ist `False`.

**Beweis:** Die Schleife läuft weiter zu `("/api/v1/devices", Role.ADMIN)` und trifft dort.
Der Test dazu (`test_auth.py:559`) prüft
`needed("POST", "/api/v1/devices/actuate") is Role.OPERATOR` — einen Pfad, den es nicht
gibt. Er ist grün und belegt nichts.

**Auswirkung:** Fail-closed, also kein Sicherheitsloch — aber das Rollenmodell tut nicht,
was es beschreibt. Ein `operator` ist definiert als „bedienen: Geräte schalten … Der Alltag
am Zelt" (`auth/models.py:29`) und kann genau das nicht. Wer am Zelt steht, braucht dafür
`admin` — und `admin` darf dann auch die Sicherheitsgrenzen verschieben. Die Trennung, die
P0-1 aushebelt, wird hier von der anderen Seite unbrauchbar.

**Fix:** Die Regel muss ein Muster prüfen, kein Präfix — oder, besser, an den Endpunkt
wandern. Der Test muss den echten Pfad benutzen.
**Aufwand:** S · **Risiko:** niedrig

---

### [P1] `max(Measurement.time)` bei jeder Schalthandlung, ohne passenden Index

**Kategorie:** Performance
**Ort:** `backend/automation/gateway.py:_build_context` (der `newest = await session.scalar(
select(func.max(Measurement.time)) …)`-Block); Indizes in `backend/sensors/models.py`
(`__table_args__` von `Measurement`)

**Problem:** `_build_context` läuft bei **jeder** Schalthandlung. Es stellt vier Abfragen,
und eine davon ist unbegrenzt teuer:

```
select(func.max(Measurement.time)).where(
    Measurement.grow_id == grow_id, Measurement.quality > 0.0
)
```

Vorhanden sind `ix_measurement_grow_type_time (grow_id, sensor_type_id, time)` und
`ix_measurement_zone_time (zone_id, time)`. Die Abfrage bindet `grow_id`, aber nicht
`sensor_type_id` — die zweite Spalte des Index. Damit gibt es keinen Weg, aus diesem Index
den größten `time`-Wert zu ziehen; PostgreSQL muss je Chunk alle Zeilen des Grows lesen.
Die beiden `_latest`-Abfragen daneben binden `grow_id` **und** `sensor_type_id` und nutzen
denselben Index optimal — der Unterschied ist genau die fehlende zweite Spalte.

**Beweis (Komplexität und Größenordnung):** O(Zeilen des Grows) statt O(log n). Ein Grow mit
sechs Sensoren im 10-Sekunden-Takt (das schnellste Intervall aus §14) über 104 Tage sind
6 × 104 × 8 640 ≈ **5,4 Mio. Zeilen**. Diese Abfrage läuft im Automationszyklus je
geschaltetem Gerät, also bis zu mehrfach alle 10 s, auf einem Raspberry Pi.

**Auswirkung:** Die Regelung wird gegen Ende eines Grows langsamer, und zwar linear mit
seiner Länge — der Zustand, in dem eine falsche Entscheidung am teuersten ist. Im
schlimmsten Fall überschreitet ein Zyklus sein 10-Sekunden-Fenster; der Scheduler läuft
dann dauerhaft hinterher, ohne dass irgendetwas Fehler meldet.

**Fix:** Index `(grow_id, time)` auf `measurement` und die Abfrage von `max()` auf
`ORDER BY time DESC LIMIT 1` umstellen — dann ist es ein Index-Scan mit einem billigen
Filter auf `quality`. Migration + Zeilenänderung.
**Aufwand:** S · **Risiko:** niedrig (additiver Index)

---

### [P1] Jede Anfrage mit Cookie kostet einen Scan über alle offenen Sitzungen — plus einen Schreib-Commit

**Kategorie:** Performance
**Ort:** `backend/auth/service.py:resolve`; `backend/auth/models.py` (`Index
"ix_app_session_token"`); `backend/api/auth_guard.py:dispatch`

**Problem:** Der Sitzungs-Hash ist **gesalzen** (`hash_token` → `sha256$<salt>$<hash>`).
Ein gesalzener Hash ist nicht nachschlagbar. `resolve` lädt darum **alle** nicht
abgelaufenen Sitzungen und prüft sie einzeln durch. Die Middleware ruft das bei jeder
Anfrage auf, die ein Cookie trägt, in einer **eigenen** Session, und committet danach.

Drei Folgen:

1. Der Index `ix_app_session_token` auf `token_hash` ist **nie benutzbar**. Sein Docstring
   sagt das Gegenteil: „Der Index für die Prüfung bei **jedem** Aufruf: sie muss ein
   indizierter Zugriff sein, sonst kostet die Anmeldepflicht bei jeder Abfrage einen
   Tabellenscan." Der Index kostet nur Schreibaufwand und tut nichts.
2. `resolve` schreibt `row.last_seen_at = now`, und die Middleware committet. **Jede
   Leseanfrage ist damit eine Schreibtransaktion.**
3. Abgelaufene Sitzungen werden nie gelöscht (ausdrücklich so entschieden). Bei 30 Tagen
   Gültigkeit wächst die Menge mit jeder Anmeldung; die Filterbedingung `expires_at > now`
   hält sie im Rahmen, aber die geprüfte Menge ist alles, was in 30 Tagen angemeldet wurde.

**Beweis:** O(offene Sitzungen) SHA-256-Berechnungen und ein voller Scan der Tabelle je
Anfrage, plus ein `COMMIT`. Beim Dashboard, das im Sekundentakt abfragt, ist das eine
Schreibtransaktion pro Sekunde pro offenem Browser-Tab — für einen reinen Lesezugriff.

**Auswirkung:** Nicht dramatisch bei fünf Benutzern, aber es ist der Pfad, den **jede
einzelne Anfrage** nimmt, und er ist der einzige im System, dessen Kosten mit der Zahl der
Anmeldungen wachsen, ohne dass irgendwo etwas dagegen aufräumt.

**Fix:** Ein Sitzungstoken hat 256 Bit Entropie — genau das Argument, mit dem ADR-0008 für
Node-Tokens den langsamen Hash ablehnt. Bei 256 Bit gibt es nichts zu erraten, also braucht
es kein Salz: ein **schlüsselloser oder mit Serverschlüssel gehashter** (HMAC) Wert ist
nachschlagbar und genauso sicher gegen „wer die Datenbank liest, kann sich anmelden". Damit
wird der vorhandene Index tatsächlich benutzt, und der Zugriff ist ein Punkt-Lookup.
Zusätzlich `last_seen_at` nur schreiben, wenn es sich um mehr als eine Minute ändert, und
abgelaufene Sitzungen in einer der bestehenden Aufräumschleifen entfernen.
**Aufwand:** M · **Risiko:** mittel (bestehende Sitzungen werden ungültig — Migration muss
das sagen)

---

### [P1] Kein Schutz gegen wiederholte Anmeldeversuche, und PBKDF2 blockiert den Event-Loop

**Kategorie:** Sicherheit / Performance
**Ort:** `backend/core/secrets.py` (`PASSWORD_ROUNDS = 600_000`, `hash_password`,
`verify_password`); `backend/api/v1/auth.py:112`; `backend/auth/service.py:login`;
`backend/api/auth_guard.py:40` (`OPEN_PATHS`)

**Problem:** `hashlib.pbkdf2_hmac` mit 600 000 Runden läuft **synchron im Event-Loop**. Der
Docstring nennt die Kosten selbst: „Gemessen im Container dieses Projekts: 57 ms; auf einem
Raspberry Pi ist mit dem Fünf- bis Achtfachen zu rechnen, also 0,3–0,5 s je Anmeldung."
`/api/v1/auth/login` steht in `OPEN_PATHS`, ist also ohne Anmeldung erreichbar, und es gibt
weder Verzögerung nach Fehlversuchen noch Sperre noch Begrenzung.

**Beweis:** asyncio ist einthreadig. Während der 0,3–0,5 s läuft **nichts anderes** — kein
Automationszyklus, keine Telemetrie-Annahme, keine Alarmprüfung. Zehn Anmeldeversuche pro
Sekunde von einem einzigen Client genügen, um den Prozess dauerhaft zu blockieren; die
Rundenzahl, die das Passwort schützt, ist dabei der Hebel des Angreifers.

**Auswirkung:** Ein nicht angemeldeter Client kann die Regelung einer laufenden Anlage
anhalten. Bei einem System, dessen erklärter Zweck das Schalten von Lampen, Heizung und
Pumpen ist, ist ein stehender Regelkreis kein Verfügbarkeitsproblem, sondern ein
Sachschaden. Zweitens: ohne Sperre ist das Durchprobieren von Passwörtern nur durch die
Rundenzahl begrenzt.

**Fix:** `verify_password` und `hash_password` über `asyncio.to_thread` (das Muster ist im
Projekt vorhanden, `core/encryption.py:138`). Zusätzlich eine Fehlversuchszählung je
Anmeldename mit wachsender Verzögerung — im Speicher genügt, es ist ein Prozess.
**Aufwand:** M · **Risiko:** niedrig

---

### [P1] Fail-Safe schaltet Gerät für Gerät und wartet dabei je Gerät auf den Treiber

**Kategorie:** Korrektheit (Sicherheitsfunktion)
**Ort:** `backend/automation/gateway.py:apply_all`, `:enter_fail_safe`, `:apply`;
`drivers/mqtt.py:200` (`command_timeout_s`, Standard 5 s)

**Problem:** `enter_fail_safe` baut die Liste der Zielzustände und ruft `apply_all`, das die
Wünsche in einer `for`-Schleife nacheinander abarbeitet. Jedes `apply` öffnet eine eigene
Datenbank-Session, hält sie offen und ruft **darin** `driver.set_state()` — einen externen
Aufruf mit bis zu 5 s Wartezeit auf die MQTT-Bestätigung.

**Beweis:** Bei acht Geräten und einem nicht erreichbaren Broker vergehen bis zum letzten
Gerät 8 × 5 s = **40 s**. Zusätzlich ist über die gesamte Dauer eine Transaktion offen;
bei `database_pool_size = 10` ist das für einen einzelnen Fail-Safe unkritisch, für den
regulären Automationszyklus mit gleichzeitigen Anfragen aber eine unnötig lange gehaltene
Verbindung.

**Auswirkung:** Der Fail-Safe ist der Mechanismus, der greift, wenn sonst nichts mehr
greift (§36). Eine Antwortzeit, die mit der Zahl der Geräte wächst und beim
wahrscheinlichsten Auslöser — Broker weg — am längsten ist, ist die falsche
Kostenverteilung. Genau dann sollen alle Geräte **gleichzeitig** in den sicheren Zustand.

**Fix:** In `enter_fail_safe` die Wünsche mit `asyncio.gather` und einem
Nebenläufigkeitslimit ausführen. Den Treiberaufruf aus der offenen Transaktion herausziehen:
Kontext lesen und Session schließen, schalten, dann in einer zweiten kurzen Transaktion den
Audit-Eintrag schreiben. Die dokumentierte Reihenfolge (Audit entsteht mit der Aktion) bleibt
erhalten.
**Aufwand:** M · **Risiko:** mittel — der Schaltpfad ist der empfindlichste Code im Projekt,
und er ist gut getestet; die Änderung darf die Reihenfolge Wunsch → Safety → Treiber →
Zustand → Audit nicht antasten.

---

### [P2-1] Offset-Paginierung auf zwei wachsenden Tabellen

**Kategorie:** Performance · **Ort:** `backend/api/v1/audit.py:70` (`offset`),
`backend/api/v1/events.py`
`audit_entry` wächst mit jeder Schalthandlung — im 10-Sekunden-Takt über einen 104-Tage-Grow
sind das Größenordnung 10⁶ Zeilen. `OFFSET n` liest n Zeilen und wirft sie weg.
**Fix:** Cursor auf `(occurred_at, id)`. **Aufwand:** M

### [P2-2] Geldbeträge als `float`

**Kategorie:** Korrektheit · **Ort:** `backend/grow/models.py:304` (`CostEntry.amount`),
`:93` (`electricity_price_per_kwh`), `backend/analytics/energy.py:112`,
`backend/analytics/report.py`
Binäres Gleitkomma kann 0,1 nicht darstellen; über eine Summe vieler Posten driftet das
Ergebnis. Für einen Grow-Kostenblock ist der Fehler klein und wird beim Runden auf zwei
Stellen unsichtbar — aber die Beträge stehen im Report (§41), im Export (§64) und im
Vergleich zweier Grows, und dort ist „die Summe der Posten ist nicht die angezeigte Summe"
eine Frage, die niemand beantworten kann.
**Fix:** `Numeric(12, 2)` für Beträge, `Decimal` im Code. **Aufwand:** M ·
**Risiko:** mittel (Migration + jede Rechenstelle)

### [P2-3] Alarm-Zustellung läuft seriell durch alle Kanäle

**Kategorie:** Performance · **Ort:** `backend/alerts/engine.py:_notify`
Jeder Kanal wird nacheinander mit eigenem Timeout angesprochen. Drei tote Webhooks
verzögern die Alarmschleife um die Summe ihrer Timeouts — und das ist der Fall, in dem der
Alarm zählt. **Fix:** `asyncio.gather` über die Kanäle. **Aufwand:** S

### [P2-4] Keine technischen Metriken auf den Hot Paths

**Kategorie:** Wartbarkeit/Betrieb · **Ort:** projektweit
Es gibt strukturierte Logs mit Korrelations-ID und ein sehr aussagekräftiges `/health` — aber
keine Zeitreihe über Zyklusdauer, Ingest-Rate, Queue-Überlauf oder Fehlerquote. Genau die
Verschlechterung aus P1-5 (Zyklus wird langsamer, während der Grow wächst) ist ohne solche
Zahlen unsichtbar, bis jemand sie bemerkt. Passend zum Projekt wäre keine
Prometheus-Abhängigkeit, sondern ein `derived_metric`-artiger Selbstmesswert. **Aufwand:** M

### [P2-5] `POST /devices/{id}/actuate` ist nicht idempotent

**Kategorie:** Korrektheit · **Ort:** `backend/api/v1/devices.py:515`
Ein wiederholter Aufruf (Netz-Timeout, Doppelklick, Retry) schaltet zweimal und erzeugt zwei
Audit-Einträge. Bei einer Pumpe ist die zweite Ausbringung die, die zählt. Die Safety Policy
fängt das teilweise über `min_switch_interval_s` ab, aber nicht als Aussage über
„derselbe Wunsch". **Fix:** optionaler `Idempotency-Key`, im Audit-Eintrag geführt.
**Aufwand:** M

### [P2-6] Zwei Fehlerformate am Draht

**Kategorie:** Wartbarkeit · **Ort:** `backend/core/errors.py` + `api/main.py:369` gegen
~70 `raise HTTPException(...)` in `api/v1/`
Die Fehlerhierarchie liefert `{code, message, details, correlation_id}`; `HTTPException`
liefert `{detail}`. Das Frontend musste dafür `readDetail` bauen
(`frontend/lib/api.ts:37`), das drei Formen unterscheidet — der Kommentar dort beschreibt
einen echten Seitenabsturz aus dieser Uneinheitlichkeit. Ein Client kann sich auf `code`
nicht verlassen, obwohl `errors.py` genau das verspricht.
**Fix:** ein Exception-Handler für `HTTPException`, der auf dasselbe Format abbildet.
**Aufwand:** S · **Risiko:** niedrig

### [P2-7] `_require_owner` antwortet 422 statt 403

**Kategorie:** Korrektheit · **Ort:** `backend/api/v1/auth.py:296`
`ValidationError` hat `status_code = 422`. Eine abgelehnte Berechtigung als „Eingabe
ungültig" zu melden, ist für einen Client nicht von einem Tippfehler zu unterscheiden.
**Fix:** eigener `ForbiddenError` mit 403. **Aufwand:** S

### [P2-8] `frontend/app/setup/page.tsx` — 2 612 Zeilen

**Kategorie:** Wartbarkeit
Ein Viertel des gesamten Frontends in einer Datei. Die Reiter-Struktur (WP-077) ist da; die
Aufteilung in eine Datei je Reiter ist der offensichtliche nächste Schritt. **Aufwand:** M

### [P3] Kleinigkeiten

* `api/v1/grows.py:376` — `compare_grows` holt die Grows einzeln per `session.get`; ein
  `where(Grow.id.in_(...))` wäre eine Abfrage statt n. Bei zwei bis fünf IDs ohne Wirkung.
* `sensors/ingest.py:_publish` — je Messwert ein `EventBus.publish`, und jedes `publish` ist
  ein `asyncio.gather` über alle Abonnenten. Bei einem Stapel von 100 Werten sind das 100
  Fan-outs statt eines Sammel-Events.
* `api/v1/realtime.py:on_event` — `translate(event)` läuft je Abonnent erneut, obwohl das
  Ergebnis für alle gleich ist.
* `api/node_auth.py:_matching_node` — ohne `X-Node-Id` werden alle Nodes durchprobiert. Bei
  SHA-256 und einer Handvoll Nodes belanglos; als Muster derselbe Fehler wie P1-6, nur ohne
  Folgen.
* `api/middleware.py:34` — `try: … finally: pass`. Der `finally`-Block tut nichts.
* Der WebSocket begrenzt die Zahl gleichzeitiger Abonnenten nicht.

---

## 4. Was ausdrücklich **kein** Befund ist

Damit die Liste oben nicht den Eindruck erweckt, das Übrige sei ungeprüft:

* **Timeouts:** jeder externe Aufruf hat einen. Ich habe alle `httpx`-Aufrufstellen,
  `drivers/`, `core/s3.py` und `devices/mqtt.py` einzeln geprüft. Kein Fund.
* **Injection:** keine string-gebauten Queries. Die einzige `text()`-Verwendung ist
  `SELECT to_regclass('public.sensor_type')` ohne Parameter.
* **Secrets:** kein Geheimnis im Repository, Node-Tokens und Passwörter nur als Hash,
  `redact_text` vor dem Schreiben von Fehlertexten in die Datenbank, ausdrücklich kein
  gekürztes Token im Log.
* **Krypto:** nichts Eigenes. PBKDF2 mit OWASP-Rundenzahl, Rundenzahl im gespeicherten Wert,
  `needs_rehash`, `hmac.compare_digest` statt `==`.
* **Upload:** Bildformat wird am **Inhalt** geprüft, nicht an Endung oder `Content-Type`,
  ohne Bildbibliothek. Größenbegrenzung aus der Konfiguration. Pfade entstehen an genau
  einer Stelle (`media/storage.py`) — kein Path Traversal möglich.
* **Reihenfolge Datei/Zeile** in der Bildablage ist in beide Richtungen richtig herum
  begründet und implementiert.
* **Zeitzonen:** Tagesgrenzen werden in Ortszeit gerechnet, mit Begründung an jeder Stelle,
  an der es zählt (Energie, Report, Retention).
* **Nebenläufige Fehler in Schleifen:** die Hintergrundschleifen fangen `Exception`, loggen
  und laufen weiter, `CancelledError` wird durchgereicht — an allen sechs Stellen gleich.
* **Graceful Shutdown:** `lifespan` bricht alle Tasks ab, wartet sie ab und schließt den
  Kontext in definierter Reihenfolge.
* **N+1:** systematisch gesucht (AST-Durchlauf über alle `for`/`while` mit `await` im
  Rumpf, 118 Stellen einzeln angesehen). Die Treffer sind fast durchweg Identity-Map-Zugriffe
  auf bereits geladene Zeilen oder Schleifen über kleine, begrenzte Mengen. Ein echtes N+1
  auf einem Hot Path habe ich **nicht** gefunden. Der Ingest lädt seine Sensoren in einer
  Abfrage, `Sensor.sensor_type` und `Sensor.zone` sind `lazy="joined"`, `Grow.sensors` und
  `Grow.devices` sind `lazy="noload"` — das ist bewusst gesetzt und richtig gesetzt.

---

## 5. Umsetzungsreihenfolge

| # | Befund | Abhängig von | Braucht Entscheidung |
|---|--------|--------------|----------------------|
| 1 | P0-1 Router-Doppelmount | — | nein |
| 2 | P0-2 `OPEN_PREFIXES` | 1 (gleiche Datei) | nein |
| 3 | P1-4 `devices/actuate`-Regel | 1, 2 | nein |
| 4 | P0-3 WebSocket ohne Anmeldung | 1–3 (gemeinsame Prüffunktion) | nein |
| 5 | P1-5 Index `(grow_id, time)` | — | nein |
| 6 | P1-7 PBKDF2 in den Thread + Fehlversuchszählung | — | nein |
| 7 | P1-6 Sitzungs-Lookup indizierbar | 6 | **ja** — bestehende Sitzungen werden ungültig |
| 8 | P1-8 Fail-Safe nebenläufig | — | nein |
| 9 | P2-6 ein Fehlerformat | — | nein |
| 10 | P2-3 Alarmkanäle nebenläufig, P2-7 403 statt 422, P3-Kleinigkeiten | — | nein |
| 11 | P2-1 Cursor-Paginierung | — | nein |
| 12 | P2-2 Geld als `Decimal` | — | **ja** — Migration über bestehende Daten |
| 13 | P2-4 Selbstmetriken, P2-5 Idempotenz, P2-8 `setup/page.tsx` teilen | — | **ja** — eigene Arbeitspakete, kein Review-Nachtrag |

Die Punkte 1–4 gehören in **einen** Schritt: sie betreffen dieselbe Datei und dieselbe
Entscheidung („woran hängt die Rollenprüfung"). Sie einzeln zu committen hieße, das Projekt
zwischendurch in einem Zustand zu lassen, in dem die Hälfte der Regeln neu und die andere
alt ist.

---

# Phase 2 — Umsetzung

Stand: 2026-09-01 · Qualitätsgate nach jeder Etappe grün (`scripts/check.sh`).
Testbestand **1711 → 1727** (16 neue Tests, 5 unverändert übersprungen).

## Was umgesetzt wurde

| Befund | Ergebnis | Commit |
|---|---|---|
| P0-1 Router-Doppelmount | erledigt | `Rollenpruefung auf Pfadsegmente` |
| P0-2 `OPEN_PREFIXES` öffnet die Node-Verwaltung | erledigt | ebenda |
| P0-3 WebSocket ohne Anmeldung | erledigt | ebenda |
| P1-4 `devices/actuate`-Regel trifft nie | erledigt | ebenda |
| P1-5 Index `(grow_id, time)` | erledigt, gemessen | `Index (grow_id, time)` |
| P1-6 Sitzungs-Lookup nicht indizierbar | erledigt, ohne Zwangsabmeldung | `Sitzungs-Hash nachschlagbar` |
| P1-7 PBKDF2 im Event-Loop, keine Fehlversuchszählung | erledigt | `Passwort-Hash in den Thread` |
| P1-8 Fail-Safe sequenziell | **teilweise** — Nebenläufigkeit ja, Transaktionsgrenze nein (siehe unten) | `Fail-Safe nebeneinander` |
| P2-2 Geld als `float` | erledigt | `Kostenbetraege als Decimal` |
| P2-3 Alarmkanäle seriell | erledigt | `ein Fehlerformat, 403 statt 422` |
| P2-6 zwei (in Wahrheit drei) Fehlerformate | erledigt, mit Übergang | ebenda |
| P2-7 403 statt 422 | erledigt | ebenda |
| P3 `compare_grows`, `try/finally: pass` | erledigt | ebenda |
| P2-1 Offset-Paginierung | **zurückgezogen**, siehe unten | — |
| P2-4, P2-5, P2-8 | **verschoben**, siehe unten | — |

## Vorher/Nachher, gemessen

### P1-5 — `max(Measurement.time)` bei jeder Schalthandlung

Gemessen mit `EXPLAIN (ANALYZE, BUFFERS)` gegen eine Tabelle mit 1,8 Mio. Zeilen aus zwei
Grows, wobei der abgefragte Grow **nicht** der ist, der die jüngsten Werte liefert — der
Normalfall, sobald zwei Zelte laufen oder ein Grow endet:

| | Zeit | Puffer | verworfene Zeilen |
|---|---|---|---|
| `max(time)`, alte Indizes | 72,3 ms | 19 335 | 900 000 |
| `ORDER BY … LIMIT 1`, alte Indizes | 52,1 ms | 19 335 | 900 000 |
| `max(time)`, mit `(grow_id, time)` | 0,039 ms | 4 | 0 |
| `ORDER BY … LIMIT 1`, mit `(grow_id, time)` | **0,010 ms** | **4** | **0** |

Faktor rund 5 000 in der Zeit, rund 4 800 in den Puffern — auf einer Entwicklungsmaschine
mit warmem Cache. Auf der Zielhardware (Raspberry Pi, kalter Cache) ist der Abstand grösser.

**Eine Korrektur an Phase 1:** dort stand, die Abfrage sei *immer* teuer. Das stimmt nicht.
Mit nur einem Grow in der Tabelle liest der Planer den Primärschlüssel rückwärts und die
erste Zeile passt — 0,059 ms. Teuer wird es erst mit einem zweiten Grow. Der Befund bleibt,
seine Bedingung ist enger als behauptet, und sie tritt bei jeder Anlage ein, die einen
zweiten Grow beginnt.

### P1-6 — Sitzungsprüfung bei jeder Anfrage

Keine Zeitmessung, sondern eine Komplexitätsaussage, die sich am Code belegen lässt:

* vorher: `SELECT` über **alle** offenen Sitzungen + O(n) SHA-256 + ein `UPDATE` + `COMMIT`,
  bei **jeder** Anfrage mit Cookie. Der Index `ix_app_session_token` war nicht benutzbar.
* nachher: ein Punkt-Zugriff über genau diesen Index. `last_seen_at` wird höchstens
  minütlich geschrieben — eine Leseanfrage ist damit auch eine.

### P1-7 — Passwort-Hash

Belegt durch einen Test, nicht durch eine Stoppuhr: während `hash_password_async` läuft,
kommt eine nebenher laufende Coroutine dran. Vorher wäre ihr Zähler 0. Eine Zeitmessung wäre
eine Zusicherung über die Maschine, auf der der Test läuft.

### P2-2 — Geld

`2,38 + 37,27 + 20,79 + 8,80` ist als `float` `69.24000000000001` und als `Decimal` `69.24`.
Beides steht im Test.

## Was jetzt anders ist am Gesamtkonzept

**Berechtigungen irren jetzt in die richtige Richtung.** Der eigentliche Fehler an P0-1 war
nicht der zweite Mount-Punkt, sondern dass ein *unbekannter* Pfad auf die *schwächste* Regel
fiel. Er bekommt jetzt `owner`. Ein zweiter Zugang wäre damit eine verschlossene Tür statt
eines Lochs — der Fehlertyp ist zu, nicht nur seine drei Ausprägungen.

**Es gibt ein Fehlerformat statt drei.** Jede Antwort trägt `code`, `message`, `details` und
`correlation_id`, auch die aus `HTTPException` und der Eingabeprüfung.

**Geld und Messung sind im Code unterscheidbar.** `Decimal` heisst „jemand hat das bezahlt",
`float` heisst „jemand hat das gemessen". Der einzige Übergang zwischen beiden ist
`analytics.costs.as_money`.

**Zwei Muster sind zurückgeholt worden, die es schon gab und die niemand benutzte:**
`prune_sessions` (seit WP-031a vorhanden, nie aufgerufen) hängt jetzt an einer
Aufräumschleife, und `asyncio.to_thread` (aus `core/encryption.py`) gilt jetzt auch für den
Passwort-Hash.

## Testlage

**Neu abgedeckt:** der Doppelmount (die App hat für `/safety/{grow_id}` keine zweite Route),
Verweigerung als Vorgabe für unbekannte Pfade, der echte Actuate-Pfad, die Node-Ausnahme in
beide Richtungen, die Ablehnung des WebSockets ohne Sitzung mit Code 1008, die
Fehlversuchszählung (Freigrenze, Deckel, je Name, Rücksetzen bei Erfolg), dass der Hash den
Event-Loop nicht blockiert, der Punkt-Zugriff auf die Sitzung, die Weitergeltung alter
Sitzungen samt Umschreiben, die Schreibsparsamkeit von `last_seen_at`, die Nebenläufigkeit
von `apply_all`, das einheitliche Fehlerformat, die exakte Summe von Beträgen und die
Existenz des Messwert-Index.

**Zwei Tests schrieben das falsche Verhalten fest** und prüfen jetzt das richtige:
`test_the_role_rules_are_read_in_order` behauptete etwas über `/api/v1/devices/actuate`,
einen Pfad, den es nicht gibt; `test_the_node_path_keeps_its_own_check` prüfte
`_open("/api/v1/nodes/abc/measurements")` — ebenfalls ein Pfad, den es nicht gibt, unter
einem Präfix, das die Verwaltung öffnete statt der Einspeisung. Beide waren grün und
belegten das Gegenteil dessen, was ihr Name behauptete. Ein dritter
(`test_only_the_hash_of_the_token_is_stored`) prüfte den Verfahrensnamen der alten
Speicherform; seine Aussage ist unverändert, der Name nicht.

**Weiter ungetestet:**

* Das Verhalten unter echter Nebenläufigkeit — zwei gleichzeitige Schaltwünsche für
  **dasselbe** Gerät. `apply_all` läuft nur über verschiedene Geräte, aber nichts im Code
  verbietet den anderen Fall, und es gibt kein optimistisches Locking auf `device_state`.
* Der Übergang alter Sitzungen ist als Unit-Test abgedeckt, nicht über einen echten
  Migrationslauf mit Bestandsdaten.
* Die Migration `0025` ist gegen eine leere Datenbank verifiziert (Frischtest, siehe Phase 3),
  nicht gegen eine mit Kostenposten aus der `float`-Zeit.

## Restrisiken und offene Punkte — vollständig

1. **P1-8 ist nur zur Hälfte erledigt.** Der Treiberaufruf liegt weiterhin **in** einer
   offenen Datenbanktransaktion. Ihn herauszuziehen hiesse, den Audit-Eintrag in eine zweite
   Transaktion zu legen — und `docs/ARCHITECTURE.md` nennt als harte Regel, dass der Eintrag
   *mit* der Aktion entsteht. Die heutige Fassung erfüllt diese Regel ohnehin nur
   scheinbar (das Gerät ist geschaltet, bevor committet wird; ein Absturz dazwischen verliert
   den Eintrag so oder so), aber sie *weiter* aufzumachen ist eine Entwurfsentscheidung und
   kein Review-Nachtrag. **Braucht eine Entscheidung.**
2. **P2-1 ziehe ich zurück.** Phase 1 nannte die Offset-Paginierung auf `audit_entry` einen
   P2-Befund. Beim Prüfen der Aufrufer: die Oberfläche ruft `/audit?grow_id=…&limit=50` auf
   und benutzt `offset` nirgends. Es gibt heute keinen Aufrufer, der tief genug blättert,
   dass es zählt. Einen Cursor zu bauen, den niemand benutzt, wäre genau die „verfrühte
   Verallgemeinerung mit genau einem Nutzer", die dieser Review an anderer Stelle kritisiert.
   Der Befund bleibt als **Beobachtungspunkt** stehen: sobald eine Ansicht tief blättert oder
   ein Export über `offset` läuft, ist er wieder einer.
3. **`detail` steht weiterhin neben `message`** in jeder Fehlerantwort. Der Zielzustand — nur
   noch ein Feld, womöglich gleich RFC 9457 — ist ein eigenes Arbeitspaket (ADR-0021).
4. **Kein optimistisches Locking auf `device_state`.** Zwei gleichzeitige Schaltwünsche für
   dasselbe Gerät sind ein Read-Modify-Write ohne Schutz. In der Praxis schaltet der
   Scheduler sequenziell je Gerät, und die Safety Policy bremst über
   `min_switch_interval_s` — aber das ist eine Wirkung, keine Zusicherung.
5. **Keine technischen Metriken** (P2-4). Genau die Verschlechterung aus P1-5 — der Zyklus
   wird langsamer, während der Grow wächst — ist ohne Zeitreihe über die Zyklusdauer
   unsichtbar, bis jemand sie bemerkt. Eigenes Arbeitspaket; passend wäre kein Prometheus,
   sondern ein Selbstmesswert in `derived_metric`.
6. **`POST /devices/{id}/actuate` ist nicht idempotent** (P2-5). Ein Retry schaltet zweimal.
   Bei einer Pumpe zählt die zweite Ausbringung. Eigenes Arbeitspaket.
7. **`frontend/app/setup/page.tsx` hat 2 612 Zeilen** (P2-8). Ein Viertel des Frontends in
   einer Datei. Die Aufteilung je Reiter ist der offensichtliche Schritt — aber das Frontend
   hat kein Testnetz ausser Typecheck und Lint, und ein Refactoring dieser Grösse ohne Netz
   im Zuge eines Reviews wäre leichtsinnig. Eigenes Arbeitspaket.
8. **Node-Tokens haben dasselbe Muster wie die Sitzungen vor P1-6**: `_matching_node` probiert
   ohne `X-Node-Id` alle Nodes durch. Bewusst nicht mit geändert — es sind eine Handvoll
   Zeilen und ein SHA-256 je Zeile, also ohne Folgen. Wenn es je Hunderte Nodes gibt, ist es
   derselbe Befund.
9. **Der WebSocket begrenzt die Zahl gleichzeitiger Abonnenten nicht**, und `translate(event)`
   läuft je Abonnent erneut, obwohl das Ergebnis für alle gleich ist. Bei einer Handvoll
   offener Browser-Tabs belanglos.
10. **`MOTHERPLANT_REQUIRE_AUTH=false` bleibt die Vorgabe.** Alle drei P0-Befunde galten nur
    für die eingeschaltete Anmeldepflicht. In der Vorgabe ist die API vollständig offen —
    das ist die dokumentierte Entscheidung aus §57 und ADR-0013, und sie steht nicht zur
    Debatte. Aber sie heisst: wer die Anlage über das eigene Netz hinaus erreichbar macht,
    muss den Schalter umlegen, und `.env.example` sagt das seit Phase 3 auch.

---

# Phase 3 — Dokumentations-Review

Geprüft gegen den Stand **nach** Phase 2: `README.md`, `docs/` (alle), `docs/adr/` (alle 21),
`.env.example`, `CLAUDE.md`, `docker/`, sowie die Docstrings an den geänderten Stellen.

## Korrigiert

| Ort | Was falsch war |
|---|---|
| `README.md` „Loslegen" | `docker compose up` allein bringt die Anlage **nicht** zum Laufen. Migrationen laufen von Hand (Absicht, siehe `SchemaMissingError`); ohne sie beendet sich das Backend. Der einzige Ort, an dem das stand, waren `DEVELOPMENT.md` und das Benutzerhandbuch — nicht die Datei, die eine neue Entwicklerin zuerst liest. |
| `README.md` „Loslegen" | Ein Absatz erklärte einen Befehl, der dreissig Zeilen weiter oben stand; dazwischen lagen drei Absätze über AI. |
| `README.md` Dokutabelle | `docs/MQTT.md` und `docs/REVIEW.md` fehlten. |
| `README.md` Dokutabelle | „fachliche Spezifikation (§1–§55)" — die Spec geht bis §77. |
| `docs/SPEC.md` Kopf | „**Status: vollständig** — §1–§76" in einer Datei, die §77 enthält. |
| `.env.example` | `MOTHERPLANT_REQUIRE_NODE_TOKEN` ist dort über zwölf Zeilen begründet; `MOTHERPLANT_REQUIRE_AUTH` — der Schalter, an dem die **gesamte** Rollenprüfung hängt — kam nicht vor. Ebensowenig `MOTHERPLANT_SESSION_COOKIE_SECURE`, dessen falscher Wert eine Anmeldung ohne sichtbaren Grund scheitern lässt. |
| `docs/adr/0013` | „eine Sitzungsabfrage kostet einen indizierten Zugriff" — war zwei Monate lang falsch (P1-6). Nachtrag, der sagt, warum. |
| `docs/adr/0013` | Die gemessenen 0,5 s für PBKDF2 standen ohne den Hinweis da, dass sie im Event-Loop liegen (P1-7). Nachtrag. |
| `backend/auth/models.py` | „dieselbe Form wie bei den Node-Tokens" — genau dieser Satz war der Anlass des Fehlers. Node-Tokens werden gegen eine **bekannte** Zeile geprüft, ein Sitzungstoken muss seine erst **finden**. |
| `backend/auth/models.py` | Der Index-Kommentar behauptete einen indizierten Zugriff, den es nicht gab. |
| `docs/DEVELOPMENT.md` | Rollenprüfung (Muster statt Präfixe, Verweigerung als Vorgabe), Node-Ausnahme (Token statt Pfad), WebSocket, Thread für den Hash, Fehlversuchszählung, deterministischer Sitzungs-Hash, Aufräumschleife. |
| `docs/BENUTZERHANDBUCH.md` | Die Live-Status-Anzeige erklärte „nicht verbunden" ohne den Fall, der ab jetzt der häufigste ist: nicht angemeldet bei eingeschalteter Anmeldepflicht. |

## Ergänzt

* **`docs/adr/0020`** — Berechtigungsprüfung an Pfadmustern, Verweigerung als Vorgabe. Hält
  fest, warum die Prüfung in einer Middleware bleibt, warum sie nicht gegen die Route prüfen
  kann (`BaseHTTPMiddleware` läuft vor dem Router), warum die Node-Ausnahme am Token hängt
  und warum der WebSocket eine bleibende Ausnahme ist.
* **`docs/adr/0021`** — Ein Fehlerformat, mit Übergang statt Bruch. Hält fest, warum `detail`
  daneben stehen bleibt und was der Zielzustand wäre.
* **`docs/ARCHITECTURE.md`, Abschnitt „Kanonische Muster"** — eine Tabelle mit *der einen*
  Antwort je Frage: Fehler, Berechtigung, Node-Anmeldung, Zeit, Konfiguration, Validierung,
  Datenzugriff, Modulkommunikation, Geld gegen Messung, Paginierung, Event-Loop. Dazu die
  zwei Punkte, die bewusst noch nicht am Ziel sind. **Ohne diese Tabelle erfindet das nächste
  Modul die Muster neu** — und genau daraus sind die Befunde P2-2, P2-6 und P2-7 entstanden.

## Verifiziert statt angenommen

Der Frischstart aus der README ist **durchgespielt**, nicht behauptet: gegen eine leere
Datenbank beendet sich das Backend mit `SchemaMissingError` und nennt genau die zwei Befehle,
die jetzt in der README stehen; nach `alembic upgrade head` und `python -m core.seed` (21
Sensor-Typen, ein Beispiel-Grow) startet es. In der frisch migrierten Datenbank stehen
`cost_entry.amount` als `numeric(12,2)` und der Index `ix_measurement_grow_time` — beide neuen
Migrationen laufen also auch auf der grünen Wiese.

## Was weiterhin fehlt und eine Entscheidung braucht

1. **Ein Runbook für die wahrscheinlichsten Störungen.** `docs/BENUTZERHANDBUCH.md` hat einen
   Störungsteil für Betreiber (A.5, „Knöpfe reagieren nicht"), und `DEVELOPMENT.md` erklärt
   die Werkzeuge. Was fehlt, ist die Betriebssicht dazwischen: Broker weg, Platte voll,
   Datenbank antwortet nicht, Node stumm — je mit „woran erkenne ich es, was tue ich, was
   darf ich **nicht** tun". Der Stoff steht verstreut in `/health`, in den Alarmcodes und in
   den Docstrings der Hintergrundschleifen. Ihn zusammenzuziehen ist ein eigenes
   Arbeitspaket, kein Nachtrag.
2. **Die API-Doku wird nicht erzeugt, sondern entsteht aus FastAPI.** Das ist gut und
   ausreichend, solange `/docs` die Wahrheit ist. Ob zusätzlich ein festgeschriebenes
   OpenAPI-Dokument ins Repository gehört — als Vertrag gegenüber Clients und als Diff bei
   Änderungen — ist offen. Dafür spricht, dass eine Änderung an einem Endpunkt sonst nur
   auffällt, wenn jemand hinsieht; dagegen spricht ein weiterer Stand, der veralten kann.
3. **`docs/JOURNAL.md` und `docs/WORKPLAN.md` sind zusammen 9 000 Zeilen.** Beide sind nach
   Bauart wachsend und werden laut `CLAUDE.md` nur ausschnittsweise gelesen. Das funktioniert
   — aber es gibt keinen Punkt, an dem etwas herausfällt. Ob und wann abgeschlossene
   Arbeitspakete in ein Archiv wandern, ist eine Entscheidung über den Prozess, nicht über
   den Code.
