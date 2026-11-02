# Architektur

> **Pflanzenintelligenz (Planungsstand 2026-09-08):** Für dieses Feature gelten das
> [Produktkonzept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md) und der
> [Hardwareplan](KI_VISION_HARDWAREPLAN.md): beobachtend, ohne Aktorpfad, Pi optionaler
> Vision-Knoten. Die folgende bestehende Steuerungsarchitektur begründet keine
> Steuerungsfunktion der Pflanzenintelligenz. Dies ist keine Änderung des Laufzeitcodes.

## Schichtenmodell (verbindlich)

```
┌────────────────────────────────────────────────┐
│ User Interface   Next.js PWA · REST · WebSocket│
└───────────────────────┬────────────────────────┘
┌───────────────────────▼────────────────────────┐
│ Intelligence Layer                             │
│ AI Coordinator · Analytics · Forecast ·         │
│ Recommendations · Optimization                 │
└───────────────────────┬────────────────────────┘
┌───────────────────────▼────────────────────────┐
│ Safety Policy Engine   (Pflicht-Durchgang)     │
└───────────────────────┬────────────────────────┘
┌───────────────────────▼────────────────────────┐
│ Automation Engine   Rules · PID · Schedules    │
└───────────────────────┬────────────────────────┘
┌───────────────────────▼────────────────────────┐
│ Hardware Abstraction   DeviceDriver Registry   │
└───────────────────────┬────────────────────────┘
┌───────────────────────▼────────────────────────┐
│ Physical Hardware   ESP32 · MQTT · Modbus · …  │
└────────────────────────────────────────────────┘
```

**Harte Regeln**

1. Eine Schicht kennt nur die direkt darunterliegende. Kein Durchgriff.
2. **Es gibt genau einen Codepfad, der Aktoren schaltet:**
   `automation.gateway.ActuationGateway.apply()`, hinter
   `automation.safety.SafetyPolicy`. Jeder andere Schreibzugriff auf einen Treiber ist
   ein Bug. Nach aussen führt genau ein Endpunkt dorthin:
   `POST /api/v1/devices/{id}/actuate`.

   Der Ablauf ist festgelegt: Wunsch → Safety Policy → Treiber → Zustand festhalten →
   Audit-Eintrag. Der Audit-Eintrag entsteht **mit** der Aktion, nicht danach: sonst
   gäbe es Schaltvorgänge ohne Protokoll — genau die, bei denen etwas schiefgegangen
   ist.

   Zustand (`device_state`/`device_output`) und Audit-Eintrag werden in **einer**
   Datenbanktransaktion geschrieben (WP-507); Cache und Ereignis folgen erst nach dem
   Commit. Nicht atomar bleibt nur der Treiberaufruf davor: ein Absturz genau dort hinterlässt
   geschaltete Hardware ohne Eintrag, den der nächste Zustands-Poll korrigiert.

   Die Grow-Timeline liest tatsächliche Ausgangsänderungen direkt aus diesem
   Audit-Protokoll und mischt sie chronologisch mit `GrowEvent`. Sie legt dafür keine
   zweite Ereigniskopie an: Audit bleibt die einzige Wahrheit für Gerät, Ausgang,
   Zeitpunkt, Akteur und Begründung. Blockierte/fehlgeschlagene Versuche sowie
   Anforderungen ohne Ausgangsänderung bleiben im Audit und gelten nicht als
   Schaltung.
3. Die Intelligence Layer darf Aktoren **nie** direkt ansprechen — nur
   `propose_device_change()` (Spec §33).
4. Gerätespezifischer Code lebt ausschliesslich in `drivers/`.
5. Zielwerte, Grenzen, Intervalle, Schwellen: Konfiguration oder DB, **nie** im Code.

Die [Anleitung zu den Automatikstufen](BENUTZERHANDBUCH.md#die-autonomiestufen-0-bis-5-im-detail)
(Teil des Benutzerhandbuchs, Abschnitt B.8a) beschreibt die Laufzeitpfade für Regeln,
Empfehlungen und KI-Modus einschließlich der jeweiligen Stufenschranken und der
Abweichungen vom älteren Zielbild.
[Analyse und Datenlebenszyklus](ANALYSE_UND_DATENLEBENSZYKLUS.md) trennt dazu
Datensammlung, Analyse, Empfehlung und Handlung und dokumentiert die Aufbewahrungs-
und Löschsemantik der daraus entstehenden Daten.

## Betriebsmodi

| Modus | Beschreibung |
|-------|--------------|
| `SIMULATION` (Default in Dev) | keine Hardware, Grow-Simulator liefert Messwerte und reagiert auf Aktorik |
| `LOCAL` | Produktivbetrieb auf dem Hub, ohne Internet vollständig funktionsfähig |
| `LOCAL+CLOUD` | zusätzlich Remote-Zugriff, Backups, Push, grössere AI-Modelle |

Fällt Cloud oder Internet aus, degradiert das System auf `LOCAL` — nie auf "aus".

> **`LOCAL+CLOUD` wird nicht gebaut** (ADR-0025, 2026-09-06). Er ist ein *Spiegelbetrieb*:
> der Hub bleibt die Wahrheit, die Cloud bekommt eine Kopie. Das wäre ein Abgleich zweier
> Datenbestände samt Konflikten, Reihenfolge und Teilausfällen, und der Gewinn wäre
> Fernzugriff für Kunden, die schon alles haben. Der Modus bleibt hier als Möglichkeit
> stehen; **es gibt keinen Codepfad dorthin**, und `cloud_enabled` schaltet heute nichts.
>
> Stattdessen gibt es **zwei Formen, die einander ausschliessen**:
>
> | | **Form A — lokal** | **Form B — remote** |
> |---|---|---|
> | Hub | beim Kunden | der zentrale auf Hetzner |
> | Modus | `LOCAL` | `LOCAL`, `MOTHERPLANT_PUBLIC_INSTANCE=true` |
> | Schaltpfad | ja, vollständig | **nein** |
> | Kamera | ja (USB) | **nein**, bis WP-189 |
>
> Form B hat **keinen Aktorpfad** — nicht ausgegraut, sondern nicht vorhanden. Der Grund
> ist die Regel zwei Absätze weiter oben: es gibt genau einen Codepfad zur Hardware, und
> der steht bei den Treibern. Eine Schaltentscheidung über eine Internetleitung zu
> schicken hiesse, Safety-Entscheid und Aktor durch eine Strecke zu trennen, die ausfallen
> kann — und zwar dann, wenn eine Pumpe schon läuft.
>
> Zieltopologie: `docs/CLOUD.md`.

## Deployment

**Drei Fassungen desselben Stacks** (ADR-0025):

| | Datei(en) | Wofür |
|---|---|---|
| Entwicklung | `docker-compose.yml` | `next dev`, Quell-Mounts, alle Ports auf `BIND_ADDRESS` |
| Hub (Form A) | `+ docker-compose.prod.yml` | gebaute Images, keine Quell-Mounts |
| Kundeninstanz (Form B) | `+ docker-compose.instance.yml` | eigener Projektname, keine Host-Ports ausser MQTT/TLS, eigenes Netz je Kunde |

Dazu `docker/proxy/` als **eigenes** Compose-Projekt: ein nginx, der nach Hostname auf die
Instanzen verteilt und in jedes Instanznetz gehängt wird. Er überlebt jede einzelne
Instanz. Gefahren wird das nicht von Hand, sondern mit `scripts/instance.sh`.

Ein modularer Monolith (`backend/`) plus Frontend, gemeinsam per Docker Compose:
PostgreSQL + TimescaleDB, Mosquitto, Backend, Frontend, optional Redis.
Referenz-Hardware: Raspberry Pi 4/5. Keine Microservices, kein Kubernetes,
solange nicht zwingend erforderlich.

## Modulgrenzen im Backend

| Package | Verantwortung |
|---------|---------------|
| `core` | Konfiguration, Logging, DB-Session, Event-Bus, Zeit, Seed, Plugin-Kern, Backup |
| `api` | HTTP/WebSocket, Schemas, keine Geschäftslogik |
| `grow` | Grow, Zonen, Phasen, Profile, **Phasen-Templates** (ADR-0020), Events, Kostenposten |
| `sensors` | Sensor-Typen (datengetrieben), Telemetrie-Ingest, Derived Metrics |
| `devices` | Device Registry, Driver-Registry, State-Cache, Health, **Rollen** (`roles.py`); die regelmäßige Health-Prüfung übernimmt auch den vom Treiber gemeldeten Gerätezustand in Cache und Datenbank |
| `automation` | Rule Engine, PID (`pid.py`), Scheduler, Safety, Actuation Gateway, Action Log, **Regelsynthese** (`synthesis.py`), **AI-Modus** (`ai_mode.py`), **Logikprüfung** (`consistency.py`, WP-298) und **Automatisierungs-Wizard** (`wizard.py`, WP-299) |
| `media` | Bildablage, Kamera-Vertrag und -Register, Aufnahme-Scheduler — ADR-0009 |
| `analytics` | Aggregation, Anomalien, Stability Score, Energie, Kosten, Report, Vergleich, Experiment, Export |
| `ai` | Insights, Prognose, Digital Twin, Recommendations, Acknowledgement |
| `auth` | Benutzer, Rollen, Sitzungen — Spec §57, §58, ADR-0013 |
| `alerts` | Alerting: Sicherheitsgrenze, Zielbereich, Ereignisse, Zustellkanäle — Spec §38 |
| `observations` | Hardwareunabhängige Pflanzenbeobachtung — docs/KI_VISION_HARDWAREPLAN.md, WP-245 |
| `integrations` | Integrationen mit externen Systemen über Event-Bus/Actuation Gateway — Spec §60, §63 |
| `tests` | Unit- und Integrationstests, Simulator-Fixtures |

`drivers/` liegt nach Spec §48 neben `backend/`, wird aber als Paket `drivers`
importiert — im Container ist es deshalb in die Quell-Wurzel gemountet
(`docker/docker-compose.yml`) und im Image dorthin kopiert.

### AI-Provider

Mit dem Grow Coach (WP-501) ist auch die gesamte Sprachmodell-Anbieterschicht
(`ai.provider.AIProvider`, `ai/providers/`, Ollama/OpenAI/Anthropic/Gemini) entfernt —
kein verbliebenes Feature ruft ein Sprachmodell auf. Eine künftige KI-Fläche baut ihre
Provider-Anbindung neu, wenn sie gebraucht wird.

### Bildauswertung

`media/vision.py` ist der einzige Ort, an dem ein Bild an ein Modell geht (ADR-0019). Die
Bildfaehigkeit ist ein **eigenes** Protokoll (`ai.provider.VisionProvider`) neben
`AIProvider`, nicht eine weitere Pflichtmethode darin: nicht jedes Modell kann Bilder, und
ein Vertrag, den ein Teil der Anbieter nur mit einer Ausnahme erfuellt, ist keiner. Wer
auswerten will, fragt `AIProviderRegistry.vision()` — die gibt `None` zurueck, wenn kein
Anbieter eingestellt ist, wenn der Adapter keine Bilder kann, **oder wenn ein
Cloud-Anbieter ohne ausdrueckliche Freigabe fuer Bilder eingestellt ist**. Der letzte Fall
ist der wichtige: die Entscheidung ueber den Cloud-Versand liegt in der Registry und nicht
in jedem Aufrufer, damit sie nicht an einer Stelle vergessen werden kann.

Das Ergebnis ist eine `ImageObservation` — eine **eigene Tabelle**, nicht ein `Insight`. Ein
Insight ist ein gerechnetes Ergebnis mit nachpruefbaren Zahlen (§29); eine Bildauswertung
ist die Aussage eines Modells. Beides in einer Tabelle hiesse, im Bericht (§41) beides
gleich darzustellen — und einer Modellaussage die Genauigkeit einer Messung zu leihen.
Provider, Modellkennung und Prompt-Version stehen an jeder Zeile, sonst ist eine Reihe ueber
mehrere Wochen nicht deutbar. Es gibt von hier **keinen** Weg zur Hardware; eine Handlung
entsteht nur ueber `Recommendation` und den bestehenden Freigabepfad (ADR-0004).

Der Tool Layer (`ai/tools.py`) bildet genau Spec §33 ab. Lese-Tools greifen auf bestehende
Repositories und Modelle zu. Schreib-Tools persistieren nur Empfehlungen; auch
`propose_device_change` endet als `Recommendation(status=new, proposed_action=...)`. Erst der
bereits vorhandene Freigabe-/Autopilotpfad darf daraus ueber `ActuationGateway` eine Aktion
machen. Der Coordinator (`ai/coordinator.py`) sammelt Analytics, Forecasts und diese
strukturierten Daten; er besitzt selbst keinen Hardwarepfad.

Der Digital Twin (`ai/digital_twin.py`) lernt ausschliesslich aus dem bestehenden
Wirkungsblock des Audit Logs. Eine Modellzeile je Grow/Gerät/Messgrösse ist strukturierte
Memory: Medianwirkung, Streuung, Unsicherheit, Samples, Zeitfenster und Methode. Die
Wirkungsmessung erhält die gelernte Erwartung über einen kleinen injizierten Vertrag; das
Automation-Paket importiert die AI-Schicht nicht.

Adaptive Control ist ein optionaler `ActionAdapter` am `AutomationScheduler`: er darf einen
PID-`ProposedAction` innerhalb seiner bereits berechneten Grenzen anreichern, aber nicht
ausführen. Danach gilt unverändert `SafetyPolicy -> ActuationGateway -> DeviceDriver`.
Der Anwendungskontext steckt den Adapter ein; ohne Modell bleibt der statische PID identisch.

Die Optimization Engine (`ai/optimization.py`) verkettet diesen Adapter mit einem zweiten,
ebenfalls vorschlagsreinen Schritt. Ein persistiertes, aktiviertes Grow-Profil gewichtet
Stabilität, Energie, einen offen benannten relativen Lärm-Proxy und Stellweg/Schaltwechsel als
Verschleiss-Proxy. Kandidaten liegen nur zwischen aktuellem Ausgang und dem PID-/Twin-Ausgang.
Nicht messbare Energie wird aus der jeweiligen Summe entfernt und die verfügbaren Gewichte
werden normiert. Auswahl, Einzelwerte und Quellen landen in `ProposedAction.inputs` und damit
im Audit. Ein weiterer Geräte- oder Safety-Pfad entsteht nicht.

### Firmware

`firmware/esp32/` spiegelt dieselbe Trennung wie `drivers/` gegenüber `backend/`, nur auf
der Node-Seite (ADR-0014): `core/` ist reines, hardwareunabhängiges C++ (Fail-Safe-
Zustandsmaschine, lokaler Lichtplan, MQTT-Nutzlasten-Codec nach `docs/MQTT.md`) und nativ
testbar ohne ESP32; `src/` verdrahtet `core/` mit WiFi, MQTT (optional TLS), GPIO/PWM/0–10-V
und einem Hardware-Watchdog (`esp_task_wdt`) und ist nur kompilierbar, nicht nativ testbar.
`core/` darf `src/` nie importieren.

**Die Konfiguration eines Nodes liegt seit WP-166a ebenfalls in `core/`** (`node_config.h`,
`config_protocol.h`) und zur Laufzeit im NVS des Geräts (`src/config_store.cpp`).
`include/secrets.h` und `include/node_config.h` sind nur noch eine optionale Vorbelegung für
den Entwicklerweg — ein Binary ohne sie passt auf jeden Node, und das ist die Voraussetzung
dafür, dass der Hub generisch flashen kann (ADR-0024). Die Feldtabelle in
`core/node_config.cpp` ist die eine Stelle, an der Protokollschlüssel, NVS-Schlüssel und
Zugriff zusammenkommen; `src/config_store.cpp` übersetzt nur zwischen ihr und `Preferences`.
Die Pin-Prüfungen (ADC1 für Analogsensoren, keine reinen Eingänge für Aktoren) stehen dort
mit, weil sie sonst erst am Gerät auffielen — und dort wie defekte Hardware aussähen.

Der native Test läuft im Gate-Check
(`scripts/check.sh`) über ein eigenes, gepinntes Image (`firmware/esp32/Dockerfile.native`).
Der `esp32dev`-Hardware-Build ist manuell (`docs/DEVELOPMENT.md`) — gemessen am 2026-09-05
(Flash 76,9 % ohne Kopfdateien, 77,0 % mit Vorbelegung, RAM 14,8 %), aber nicht Teil des
automatischen Gates, da der ESP32-Toolchain-Download ohne Zielhardware keinen Zusatznachweis
bringt. Der Sprung von 60,8 % (WP-027b) ist der Preis für die zur Laufzeit umschaltbare
TLS-Verbindung: `WiFiClientSecure` wird seit WP-166a unbedingt instanziiert und damit
mitgelinkt.

**Die Erstinbetriebnahme eines Nodes läuft über den Hub** (WP-166b2, ADR-0024):
`devices/provisioning.py` beschreibt, was ein Board-Treiber können muss (finden, Factory-Image
schreiben, serielle Konsole), `devices/node_setup.py` spricht das Zeilenprotokoll der Firmware
aus WP-166a, und `api/v1/provisioning.py` reiht beides zu einem Ablauf. Den Treiber gibt es
zweimal — `drivers/esp32_serial.py` für echte Boards, `drivers/esp32_simulation.py` als
Simulation Driver (§49); ohne den zweiten wäre der Vorgang nur mit Hardware am Tisch prüfbar.
**Nach aussen gibt es keinen Gerätepfad**, sondern eine USB-Kennung — dieselbe Entscheidung
wie bei den Kameras, aus demselben Grund. Bestätigt gilt ein Node erst, wenn er sich beim Hub
meldet (`Node.commissioning`), nicht weil die serielle Ausgabe es behauptet.

**Ein Release trägt seit WP-166b1 zwei Bilder** (`devices/models.py`): das OTA-Image für
einen laufenden Node und das optionale Factory-Image ab Offset 0 für ein leeres Board. Sie
sind nicht austauschbar, sehen aber gleich aus — `api/v1/firmware.py` prüft deshalb beide
Richtungen am Inhalt. Das Factory-Image trägt **keine** Signatur: es geht über ein Kabel vom
Hub zum Board, nicht über ein Netz, und ein leerer ESP32 hätte ohnehin nichts, womit er
prüfen könnte.

Firmware-Updates laufen signiert über MQTT (WP-039b, ADR-0018): `backend/core/firmware_signing.py`
signiert ein Release beim Registrieren (ECDSA P-256), `POST /nodes/{id}/ota` stösst den Rollout
über `grow/{grow}/node/{id}/ota` an (`docs/MQTT.md`), und `firmware/esp32/src/ota.cpp` prüft die
Signatur gegen den öffentlichen Schlüssel **aus der Node-Konfiguration** (NVS, seit WP-166a —
er ist pro Anlage verschieden und kann deshalb nicht im Binary stehen), bevor auch nur ein Byte
der Datei angefragt wird; ohne Schlüssel wird das Update abgelehnt und das gesagt. Die reine Parsing-Logik des OTA-Befehls (`ParseOtaCommand`,
`core/mqtt_codec.cpp`) liegt wie der Rest von `core/` hardwareunabhängig und nativ getestet vor.

Spec §48 beschreibt die grobe Verzeichnisstruktur, §47 die Modulliste. `grow`
entspricht dem dort genannten Service `grow-management` und ist deshalb ein eigenes
Paket, obwohl §48 es nicht einzeln aufführt.

Datenfluss ist einseitig: `api -> services -> repositories -> db`.
Querverbindungen laufen über den internen Event-Bus, nicht über Direktimporte.

## Kanonische Muster

**Für jede dieser Fragen gibt es genau eine Antwort im Projekt.** Wer eine zweite baut,
baut eine, die beim nächsten Ändern vergessen wird. Der Code-Review vom 2026-09-01
(`docs/REVIEW.md`) hat die Liste geprüft und die Stellen bereinigt, an denen es zwei gab.

| Frage | Die eine Antwort | Wo |
|---|---|---|
| Wie kommt ein Fehler nach draussen? | `{code, message, details, correlation_id}` — für **jeden** Weg, auch `HTTPException` und die Eingabeprüfung | `core/errors.py`, Handler in `api/main.py`, [ADR-0021](adr/0021-ein-fehlerformat.md) |
| Wer darf was? | Eine Middleware, Muster auf Pfadsegmenten, Unbekanntes verweigert | `api/auth_guard.py`, [ADR-0022](adr/0022-berechtigungspruefung-an-pfadmustern.md) |
| Wie meldet sich ein Node an? | `X-Node-Token`, geprüft im Endpunkt | `api/node_auth.py`, [ADR-0008](adr/0008-node-tokens.md) |
| Woher kommt die Zeit? | `core.clock.Clock`, injiziert | siehe unten |
| Woher kommt Konfiguration? | `core.config.Settings`, injiziert — nie ein Modul-Global, nie hartcodiert | `core/config.py` |
| Wie wird validiert? | Pydantic an der Systemgrenze, `extra="forbid"` | `api/v1/*.py` |
| Wie wird auf die Datenbank zugegriffen? | SQLAlchemy 2.0 `select()`, `AsyncSession` je Anfrage | `core/database.py`, `api/deps.py` |
| Wie sprechen Module miteinander? | `core.events.EventBus`, nie Direktimport über Schichtgrenzen | `core/events.py` |
| Was ist Geld? | `Numeric(12,2)` / `Decimal`. Ein gerechneter Wert wird an genau einer Stelle zu Geld: `analytics.costs.as_money` | `grow/models.py` |
| Was ist eine Messung? | `float`. Eine Menge, eine Temperatur, ein kWh-Stand — nie kaufmännisch gerundet | ebenda |
| Wie wird geblättert? | `limit` + `offset`, absteigend nach Zeit | `api/v1/audit.py`, `api/v1/events.py` |
| Was blockiert den Event-Loop? | Nichts Rechenintensives. Was rechnet, geht über `asyncio.to_thread` | `core/secrets.py`, `core/encryption.py` |

Zwei Punkte darin sind **bewusst noch nicht am Ziel**, und beide stehen als offener Punkt
in `docs/REVIEW.md`:

* `detail` steht in Fehlerantworten weiterhin neben `message` — der Übergang für rund 135
  Endpunkte, siehe ADR-0021.
* Die Paginierung ist Offset-basiert. Auf einer wachsenden Tabelle ist das die falsche
  Wahl; heute blättert kein Aufrufer tief genug, dass es zählt, und einen Cursor zu bauen,
  den niemand benutzt, wäre die andere Art von Fehler.

## Zeit

Kein Modul ruft `datetime.now()` direkt auf. Zeit kommt aus `core.clock.Clock`:
`SystemClock` im Betrieb, `SimulationClock` im Zeitraffer (§49), `FrozenClock` in
Tests. Ohne diese Abstraktion sind Cooldowns (§18) und Hysterese (§19) nicht
testbar, und der Simulationsmodus könnte keinen Grow-Tag in Sekunden durchspielen.

## Datenhaltung

Eine Datenbank für alles (Spec §15): relationale Daten, Time-Series
(TimescaleDB-Hypertables), JSON, Events. Messwerte werden komprimiert und mit
Retention-Policy versehen; Continuous Aggregates liefern die Chart-Zeiträume.

**Eine Ausnahme, und sie ist begründet: Bilder.** Sie liegen als Dateien in einem
Volume (`MOTHERPLANT_MEDIA_ROOT`), nicht als Blobs — ADR-0009 wägt das aus. Kurz: 4–9 GB
je Grow machen `pg_dump` zu einer Sicherung, die auf einer Box in Raspberry-Pi-Klasse
niemand mehr macht, und ffmpeg liest Bildfolgen für ein Timelapse als Dateien.

Die **Datenbankzeile bleibt die Wahrheit darüber, welche Bilder es gibt**; das Volume
hält nur den Inhalt. Der Preis dieser Ausnahme — beides kann auseinanderlaufen — wird
bezahlt und nicht weggewogen: feste Reihenfolge beim Schreiben und Löschen,
`GET /images/orphans` benennt Abweichungen, und ein Backup umfasst darum **zwei** Dinge.

**Das Volume kann auch der geteilte USB-Stick sein** (`Settings.media_target`, WP-515):
derselbe Datenträger, den das Backup schon verwaltet (`core.usb_storage`), in einem
eigenen Unterordner `kamera/` neben `motherplant-backups/`. Eine Verwaltung (mounten,
formatieren, Status) für beide Nutzungen — Backup → USB-Stick bleibt die einzige
Oberfläche dafür. `media.storage.resolve_root`/`build_store` lösen das Ziel bei jedem
Zugriff frisch auf, statt es einmal zu fixieren: fehlt der Stick, scheitert eine
Aufnahme mit einem Grund (dieselbe Haltung wie `backup_target`, kein stilles Ausweichen
auf die interne Platte). Wechselt das Ziel, wandern bestehende Bilder nicht mit — genau
wie ältere Backup-Generationen an ihrem bisherigen Ort bleiben.

## Explizite Komplettlöschung (UX-021)

Die vom Benutzer bestätigte Komplettlöschung ist eine Ausnahme zur standardmäßigen
Historienerhaltung: `grow/deletion.py` bereinigt grow-spezifische Tabellen und Medien,
während wiederverwendbare Hardware erhalten bleibt. API, Transaktionsgrenzen und
Timescale-/Dateisystem-Behandlung stehen in [GROW-DELETION.md](GROW-DELETION.md).

### Kamerazugriff im Produktionscontainer

Der gemeinsame V4L2-Kern erzeugt Videoknoten im privaten, UID 10001 gehörenden
Verzeichnis `/run/motherplant-camera` (ADR-0033). `MOTHERPLANT_CAMERA_DEVICE_ROOT`
überschreibt nur den Geräteordner; die stabile USB-Kennung bleibt unverändert.
Die vorhandene CAP_MKNOD und Geräte-Cgroup erlauben dynamische Erkennung ohne
root-Server und ohne Host-`/dev`-Mount.


### Auflösung der manuellen Gerätestärke (WP-348)

`DeviceCapabilities.output_step` meldet optional die diskrete Schrittweite in
Prozentpunkten ab null. Der AC-Infinity-Treiber leitet sie aus seiner Stufenzahl ab.
Die Geräteansicht verwendet diese Auflösung für Rastschritte und Stufenanzeige,
bei bis zu 20 Stufen zusätzlich direkt anklickbare Punkte. Die wirksame Obergrenze
wird auf eine erreichbare Stufe abgerundet. Ohne diese Capability bleibt die
Prozentbedienung erhalten. Schaltanfragen bleiben Prozentwerte im bestehenden Gateway.
Vibration beim Stufenwechsel ist eine optionale Browserfunktion; die sichtbare
Rückmeldung und Tastaturbedienung funktionieren auch ohne Vibrationsunterstützung.
