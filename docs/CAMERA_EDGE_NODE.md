# Raspberry Pi Camera Edge Node

**Status:** Proposal / Implementierungsbriefing  
**Ziel:** Eine kleine, robuste Edge-Runtime für Raspberry Pi, die eine lokale USB-/UVC-Kamera betreibt, periodisch Bilder aufnimmt und diese authentifiziert an die AutoFlower-Cloud überträgt.

---

## 1. Kurzfassung

AutoFlower soll neben ESP32-/M5Stack-Hardware einen zweiten Typ von Edge-Gerät unterstützen: einen **Raspberry Pi Camera Edge Node**.

Der Pi ist dabei **kein kompletter AutoFlower-Server**, **kein Local Hub** und **keine künstliche ESP32-Emulation**. Er ist eine eigenständige Runtime-Komponente innerhalb desselben Monorepos.

Seine Aufgabe ist bewusst klein:

1. eine USB-/UVC-Kamera erkennen,
2. nach Zeitplan ein JPEG aufnehmen,
3. das Bild lokal sicher zwischenspeichern,
4. es per HTTPS an die AutoFlower-Cloud übertragen,
5. fehlgeschlagene Uploads später zuverlässig nachholen,
6. seinen Zustand optional als Health/Heartbeat melden.

Der erste konkrete Ziel-Use-Case ist:

> Raspberry Pi 4 + USB-Kamera, z. B. Logitech BRIO, nimmt ungefähr einmal pro Stunde ein Bild im Grow-Zelt auf und überträgt es an AutoFlower Cloud. Die Cloud behandelt das Bild anschließend genauso wie andere Kameraaufnahmen: Speicherung, Timeline, Timelapse, Vergleich und AI/Vision-Analyse.

---

## 2. Motivation

Eine ESP32-/M5Stack-Kamera ist als günstige, kompakte Standardlösung sinnvoll. Für hochwertige Bildanalyse gibt es jedoch gute Gründe für eine leistungsfähigere Kamera an einem Linux-Edge-Gerät:

- höhere und reproduzierbarere Bildqualität,
- bessere Optik,
- bessere Kontrolle von Belichtung, Fokus und Weißabgleich,
- Verwendung hochwertiger UVC-Webcams,
- stabile 24/7-Linux-Umgebung,
- lokale Pufferung bei Internet-Ausfall,
- zukünftige Erweiterbarkeit für weitere Kamera- oder Edge-Funktionen.

AutoFlower besitzt bereits einen produktionsnahen V4L2-Kameratreiber unter:

```text
drivers/camera_v4l2.py
```

Dieser Code enthält bereits wichtige Bausteine, die nicht neu erfunden werden sollen:

- USB-/UVC-Kameraerkennung,
- stabile Kameraidentifikation statt dauerhaftem Vertrauen auf `/dev/video0`,
- Aufnahme per `v4l2-ctl`,
- MJPEG/JPEG-Aufnahme,
- konfigurierbare Auflösung,
- Warm-up-Frames,
- Kamera-Controls,
- Fokus-/Belichtungs-/Weißabgleich-Steuerung,
- Fehlerbehandlung.

Die Edge-Runtime soll diese Fähigkeiten wiederverwenden oder in einen gemeinsam nutzbaren Hardware-Baustein refaktorieren.

---

## 3. Abgrenzung der Rollen

AutoFlower soll langfristig drei klar getrennte Hardware-/Runtime-Rollen kennen.

### 3.1 Sensor Node

Typische Hardware:

- ESP32,
- M5Stack Atom / AtomS3,
- Olimex ESP32,
- ähnliche Mikrocontroller.

Aufgabe:

- Sensorwerte erfassen,
- Telemetrie übertragen,
- bei Bedarf einfache Aktorik,
- sehr kleiner Ressourcenbedarf.

Beispiel:

```text
ESP32 + Temperatur-/Feuchtesensor
        |
        +--> HTTPS / MQTT --> AutoFlower
```

### 3.2 Camera Edge Node

Typische Hardware:

- Raspberry Pi 4 oder neuer,
- Raspberry Pi OS / Debian,
- USB-/UVC-Kamera, z. B. Logitech BRIO.

Aufgabe:

- Kamera lokal betreiben,
- Bilder nach Zeitplan aufnehmen,
- Bilder puffern,
- Bilder sicher zur Cloud hochladen,
- optional Health/Heartbeat liefern.

Beispiel:

```text
USB-Kamera
    |
    v
Raspberry Pi
    |
    +--> HTTPS Image Ingest --> AutoFlower Cloud
```

### 3.3 Local Hub

Typische Hardware:

- Intel NUC,
- Mini-PC,
- ggf. leistungsfähiger Raspberry Pi.

Aufgabe:

- vollständiger AutoFlower-Stack,
- Backend,
- Datenbank,
- Frontend,
- Automatisierung,
- lokale Gerätekommunikation,
- optional lokale AI.

Ein Camera Edge Node ist **kein Local Hub**.

---

## 4. Deployment-Modell

Die Komponenten bleiben im selben Repository, sind aber eigenständige Deployables.

Zielbild:

```text
motherplant.io/
├── backend/
├── frontend/
├── firmware/
├── drivers/
├── edge/
│   └── camera-node/
│       ├── pyproject.toml
│       ├── README.md
│       ├── motherplant_edge/
│       │   ├── __init__.py
│       │   ├── config.py
│       │   ├── capture.py
│       │   ├── scheduler.py
│       │   ├── spool.py
│       │   ├── uploader.py
│       │   ├── health.py
│       │   └── main.py
│       ├── systemd/
│       │   └── motherplant-camera-edge.service
│       ├── scripts/
│       │   ├── install.sh
│       │   └── uninstall.sh
│       └── tests/
└── docs/
```

Die genaue Modulaufteilung kann bei der Implementierung angepasst werden. Wichtig ist die Trennung als eigenständige Runtime.

### Deployables

```text
ESP32 / M5Stack:
    motherplant-firmware.bin

Raspberry Pi:
    motherplant-camera-edge

NUC / Server:
    vollständiger AutoFlower Docker Stack
```

---

## 5. Architektur

### 5.1 Gesamtfluss

```text
                     GROW-ZELT
                        |
                 USB-/UVC-Kamera
                        |
                        v
              +--------------------+
              | Raspberry Pi       |
              | Camera Edge Node   |
              |                    |
              | - Camera discovery |
              | - V4L2 capture     |
              | - Scheduler        |
              | - Local spool      |
              | - HTTPS uploader   |
              | - Health           |
              +---------+----------+
                        |
                        | HTTPS
                        | JPEG + Metadaten
                        v
              +--------------------+
              | AutoFlower Cloud   |
              |                    |
              | Image ingest       |
              | Authentication     |
              | Image storage      |
              | DB metadata        |
              | Timeline           |
              | Timelapse          |
              | Vision / AI        |
              +--------------------+
```

### 5.2 Grundprinzip

Die Cloud soll nicht unterscheiden müssen, ob ein Bild ursprünglich von:

- ESP32-CAM,
- M5Stack CamS3,
- Raspberry Pi + Logitech BRIO,
- oder einer zukünftigen Kameraquelle

stammt.

Das gemeinsame logische Modell lautet:

> Ein authentifizierter Node liefert ein Bild einer bekannten Kamera mit Aufnahmezeitpunkt und Metadaten.

---

## 6. Bestehende AutoFlower-Komponenten, die genutzt werden sollen

### 6.1 V4L2-Kameratreiber

Vorhanden:

```text
drivers/camera_v4l2.py
```

Dieser Treiber ist die technische Basis für USB-/UVC-Kameras unter Linux.

Ziel:

- keine zweite unabhängige Implementierung für Edge bauen,
- gemeinsamen Capture-Kern extrahieren, falls die aktuellen Backend-Abhängigkeiten einen direkten Import verhindern,
- dieselbe Kameraerkennung und dieselben Capture-Regeln lokal und auf dem Edge Node verwenden.

Mögliches Refactoring:

```text
camera hardware core
        |
        +--> backend V4L2 camera plugin
        |
        +--> Raspberry Pi edge capture
```

### 6.2 Media-Pipeline

Vorhanden unter:

```text
backend/media/
```

Relevante Module:

```text
backend/media/camera.py
backend/media/capture.py
backend/media/models.py
backend/media/storage.py
backend/media/scheduler.py
backend/media/vision.py
backend/media/timelapse.py
```

Das Ziel ist, hochgeladene Edge-Bilder möglichst schnell in dieselbe bestehende Image-/Media-Welt zu überführen.

Es darf keine separate „Edge Image“-Datenwelt geben.

### 6.3 Kamera-API

Vorhanden:

```text
backend/api/v1/cameras.py
```

Aktuell kann der Server z. B. selbst eine Kamera über den konfigurierten Treiber auslösen.

Der Edge-Use-Case ist anders:

- die Kamera hängt nicht am Cloud-Server,
- der Pi nimmt lokal auf,
- der Pi sendet das fertige Bild an die Cloud.

Dafür ist ein zusätzlicher Ingest-Pfad nötig.

### 6.4 Node-Authentifizierung

Vorhanden:

```text
backend/api/node_auth.py
```

Bestehende Header:

```text
X-Node-Id
X-Node-Token
```

Diese Authentifizierung soll auch der Raspberry Pi Camera Edge Node verwenden.

Es soll **keine separate Raspberry-Pi-Authentifizierung** geben.

---

## 7. Edge-Runtime

Arbeitstitel:

```text
motherplant-camera-edge
```

Alternativ intern:

```text
motherplant-edge
```

Der MVP soll jedoch ausschließlich die Camera-Edge-Funktion enthalten.

### 7.1 Verantwortung

Die Runtime ist verantwortlich für:

- lokale Konfiguration,
- Kameraerkennung,
- Kameraaufnahme,
- Scheduling,
- persistente Offline-Queue,
- Upload,
- Retry,
- Logging,
- Health-Zustand.

### 7.2 Nicht verantwortlich

Die Runtime ist im MVP ausdrücklich **nicht** verantwortlich für:

- vollständiges AutoFlower Backend,
- lokale PostgreSQL-Datenbank,
- Frontend,
- Grow-Logik,
- Automation Engine,
- AI-Analyse,
- MQTT-Broker,
- allgemeine Sensorik,
- GPIO-Aktorik,
- ESP32-Emulation.

---

## 8. Kameraerkennung

Die Kamera darf nicht ausschließlich über einen persistent gespeicherten Pfad wie

```text
/dev/video0
```

identifiziert werden.

Linux kann Videonodes nach Reboot oder Umstecken anders nummerieren.

Der bestehende V4L2-Treiber verwendet bereits eine stabilere Identifikation anhand der Kameraeigenschaften. Dieses Verhalten soll übernommen werden.

Konfigurationsbeispiel:

```yaml
camera:
  id: cam-canopy
  device_key: "046d:085e:SERIAL:0"
  width: 3840
  height: 2160
  warmup_frames: 15
```

Ein direkter `/dev/videoX`-Pfad darf optional als Debug-/Fallback-Option erhalten bleiben.

---

## 9. Capture-Verhalten

### 9.1 Standard

Der Edge Node nimmt nach einem konfigurierten Intervall auf, initial z. B.:

```text
interval_minutes = 60
```

Ein einzelner Capture erzeugt ein JPEG plus Metadaten.

### 9.2 Bildformat

MVP:

```text
JPEG
```

Keine Videos, kein Live-Streaming.

### 9.3 Auflösung

Konfigurierbar.

Beispiel für Logitech BRIO:

```text
3840 x 2160
```

Die tatsächlich unterstützten Modi müssen durch V4L2 geprüft werden.

### 9.4 Reproduzierbarkeit

Für AI-/Vergleichsaufnahmen sind konstante Kameraeinstellungen besonders wichtig.

Wo von der Kamera unterstützt, sollen gespeichert und vor der Aufnahme angewandt werden können:

- Exposure,
- Auto Exposure an/aus,
- Focus,
- Auto Focus an/aus,
- White Balance,
- Auto White Balance an/aus,
- weitere unterstützte UVC Controls.

Der vorhandene V4L2-Treiber enthält dafür bereits wesentliche Logik.

### 9.5 Warm-up

Eine Kamera kann nach dem Öffnen mehrere Frames benötigen, bevor Belichtung/Fokus stabil sind.

Das bestehende `warmup_frames`-Verhalten soll erhalten bleiben.

---

## 10. Scheduling

MVP-Konfiguration:

```yaml
capture:
  interval_minutes: 60
```

Optional später:

```yaml
capture:
  reference_hour: 12
  night_skip_enabled: true
  night_start: "22:00"
  night_end: "06:00"
```

Wichtig:

Die Edge-Runtime muss ihre eigene Capture-Zeit steuern können. Die Cloud kann eine Kamera, die physisch am Raspberry Pi hängt, nicht über ihren lokalen V4L2-Treiber auslösen.

Später kann die Cloud Konfigurationsänderungen an den Edge Node verteilen. Das ist nicht zwingend Teil des ersten MVP.

---

## 11. Persistente Offline-Queue / Spool

Die Offline-Queue ist Pflichtbestandteil des MVP.

Ein temporärer Netzwerkausfall darf keine Aufnahme verlieren.

Beispiel:

```text
14:00 Bild aufgenommen -> Upload fehlgeschlagen -> lokal behalten
15:00 Bild aufgenommen -> Upload fehlgeschlagen -> lokal behalten
16:00 Bild aufgenommen -> Upload fehlgeschlagen -> lokal behalten
16:23 Internet wieder verfügbar
      -> 14:00 hochladen
      -> 15:00 hochladen
      -> 16:00 hochladen
      -> erfolgreiche lokale Dateien entfernen
```

### 11.1 Vorschlag Dateisystem

```text
/var/lib/motherplant-camera-edge/
├── spool/
│   ├── <capture-id>.jpg
│   └── <capture-id>.json
└── state/
```

Alternativ kann eine einzelne kleine SQLite-Datei als Queue-Metadatenbank benutzt werden. Für den MVP reicht auch eine robuste dateibasierte Queue.

### 11.2 Anforderungen

- Queue überlebt Prozessneustart.
- Queue überlebt Raspberry-Pi-Reboot.
- JPEG wird erst gelöscht, wenn die Cloud den Upload bestätigt hat.
- Upload-Reihenfolge bevorzugt älteste Aufnahme zuerst.
- Queue braucht ein konfigurierbares Speicherlimit.
- Bei vollem Speicher darf der Prozess nicht unkontrolliert das Root-Dateisystem füllen.

### 11.3 Backpressure

Vorschlag:

```text
max_spool_bytes
max_spool_age_days
```

Bei Überschreitung:

- Fehlerzustand sichtbar machen,
- definierte Retention anwenden,
- niemals still und unkontrolliert Speicher füllen.

Welche Aufnahmen zuerst gelöscht werden dürfen, muss bewusst spezifiziert werden. Default-Empfehlung: älteste nicht hochgeladene Aufnahme nur als letzter Notfall verwerfen und den Zustand deutlich melden.

---

## 12. Aufnahme-ID und Idempotenz

Jede lokale Aufnahme erhält **vor dem ersten Uploadversuch** eine stabile eindeutige ID.

Beispiel:

```text
capture_id = UUID
```

Diese ID bleibt bei allen Retries gleich.

Warum:

Der typische Fehlerfall ist:

1. Cloud speichert Bild,
2. Antwort an den Pi geht verloren,
3. Pi glaubt, Upload sei fehlgeschlagen,
4. Pi sendet erneut.

Ohne Idempotenz würde dasselbe Bild doppelt gespeichert.

Der Cloud-Ingest muss deshalb dieselbe `capture_id` bei erneutem Upload erkennen und idempotent beantworten.

---

## 13. Zeitstempel

Der relevante Aufnahmezeitpunkt ist:

```text
captured_at
```

Dieser wird beim Capture auf dem Raspberry Pi gesetzt.

Er darf **nicht** beim erfolgreichen späteren Upload neu erzeugt werden.

Beispiel:

```text
captured_at = 2026-09-07T14:00:03+02:00
uploaded_at = 2026-09-07T16:23:41+02:00
```

Für Timeline, Timelapse und Vision ist `captured_at` maßgeblich.

Der Raspberry Pi benötigt deshalb eine verlässliche Uhr, standardmäßig via NTP/systemd-timesyncd.

---

## 14. Cloud Image Ingest

Es wird ein dedizierter authentifizierter Ingest-Pfad benötigt.

Möglicher API-Entwurf:

```text
POST /api/v1/cameras/{camera_id}/images
```

oder klarer als Node-Ingest:

```text
POST /api/v1/ingest/cameras/{camera_id}/images
```

Die konkrete URL soll sich in die bestehende API-Struktur einfügen. Entscheidend ist die Semantik: **Der Client liefert ein bereits aufgenommenes Bild.**

### 14.1 Request

Vorschlag: `multipart/form-data`

Felder:

```text
image          JPEG-Datei
capture_id     stabile eindeutige Aufnahme-ID
captured_at    ISO-8601 mit Zeitzone
width          Pixel
height         Pixel
```

Authentifizierung:

```text
X-Node-Id: edge-growzelt-01
X-Node-Token: <secret>
```

Optional später:

```text
sha256
firmware/runtime version
camera metadata
exposure metadata
```

### 14.2 Validierung

Die Cloud muss mindestens prüfen:

- Node-Token gültig,
- Node existiert,
- Kamera existiert,
- Kamera ist diesem Node zugeordnet oder darf von ihm beliefert werden,
- Content-Type ist erlaubt,
- Datei ist tatsächlich ein unterstütztes Bild,
- Dateigröße innerhalb Limit,
- `captured_at` ist plausibel,
- `capture_id` ist syntaktisch gültig,
- `capture_id` ist idempotent.

### 14.3 Speicherung

Nach erfolgreicher Validierung soll der bestehende Image-/Storage-Pfad verwendet werden.

Das Ergebnis muss ein regulärer AutoFlower-`Image`-Datensatz sein.

Kein separates Edge-Image-Modell.

Danach sollen bestehende Funktionen ohne Sonderbehandlung funktionieren:

- Bilderliste,
- Grow-Timeline,
- Referenzbilder,
- Timelapse,
- Vision-/AI-Auswertung,
- Retention.

---

## 15. Node-Authentifizierung

Der Camera Edge Node verwendet den bestehenden Node-Token-Mechanismus.

Headers:

```text
X-Node-Id
X-Node-Token
```

Backend-Basis:

```text
backend/api/node_auth.py
```

### Sicherheitsregeln

- nur HTTPS,
- Token niemals im Log,
- Token lokal mit restriktiven Dateirechten speichern,
- pro Edge Node eigener Token,
- Token muss serverseitig widerrufbar/rotierbar sein,
- ein Node darf nicht automatisch Bilder für beliebige fremde Kameras/Tenants hochladen.

---

## 16. Multi-Tenant-Sicherheit

Für die Cloud-Version ist Tenant-Isolation zwingend.

Ein authentifizierter Edge Node darf ausschließlich auf Ressourcen seines eigenen Tenants zugreifen.

Der Server darf Tenant-/Grow-Zuordnung niemals blind aus vom Client gesendeten IDs übernehmen.

Prüfkette sinngemäß:

```text
Token
  -> Node
  -> Tenant
  -> erlaubte Kamera
  -> Grow / Zone
```

Ein Node von Tenant A darf auch mit einer erratenen `camera_id` niemals ein Bild in Tenant B schreiben.

---

## 17. Konfiguration auf dem Raspberry Pi

MVP-Vorschlag:

```text
/etc/motherplant-camera-edge/config.yaml
```

Beispiel:

```yaml
cloud:
  url: "https://cloud.motherplant.io"
  node_id: "edge-growzelt-01"
  token_file: "/etc/motherplant-camera-edge/node-token"

camera:
  id: "cam-canopy"
  device_key: "046d:085e:SERIAL:0"
  width: 3840
  height: 2160
  warmup_frames: 15

capture:
  interval_minutes: 60

spool:
  path: "/var/lib/motherplant-camera-edge/spool"
  max_bytes: 5368709120

upload:
  connect_timeout_seconds: 10
  request_timeout_seconds: 60
  retry_initial_seconds: 30
  retry_max_seconds: 1800
```

Secrets gehören nicht direkt in eine allgemein lesbare YAML-Datei.

---

## 18. Provisioning

Für den MVP kann Provisioning zunächst bewusst einfach sein.

### Phase 1

Admin legt in AutoFlower an:

1. Node,
2. Node-Token,
3. Kamera,
4. Zuordnung Kamera -> Node.

Auf dem Pi wird anschließend konfiguriert:

```text
Cloud URL
Node ID
Node Token
Camera ID
```

**Umgesetzt in WP-218 — als ein Schritt, nicht als vier.** Die vier Punkte oben sind
fachlich richtig und als Arbeitsanweisung falsch: sie beschreiben drei API-Aufrufe, und
**jeder Zwischenstand ist stumm**. Ein Node ohne Kamera ergibt am Ingest 404, eine Kamera
ohne `node_id` ergibt 403 mit einer Meldung, die absichtlich nicht verrät, was fehlt (§16),
und ohne Token kommt der Pi gar nicht erst an der Anmeldung vorbei. Wer auf halber Strecke
aufhört, sieht in der Oberfläche nichts Fehlendes.

Darum:

* **Oberfläche:** `/knoten`, Reiter „Kamera-Knoten (Raspberry Pi)". Drei Angaben, ein Klick.
  Danach stehen der Zugangsschlüssel und der fertige YAML-Ausschnitt zum Kopieren da.
* **API:** `POST /api/v1/edge-cameras` legt Node, Kamera, Zuordnung und Token in **einer**
  Transaktion an — alles oder nichts.
* **Ein vorhandenes Token wird nicht stillschweigend ersetzt** (409). Ein neues macht den
  laufenden Pi sofort stumm; das darf kein Nebeneffekt eines zweiten Klicks sein.
* **Die Kamera bekommt beim Einrichten keinen Zeitplan** (`driver_type="edge"`,
  `interval_minutes` leer) — der mitgelieferte YAML-Takt gilt als Startwert.
  **Seit WP-547 (Umkehr von WP-218, auf Wunsch des Benutzers) darf die Oberfläche
  danach einen Takt setzen:** der Node holt ihn über `GET /api/v1/ingest/cameras/{id}/
  config` ab (dieselbe Stelle wie die Bild-`controls`, ADR-0029) und übernimmt ihn ohne
  Neueinrichtung. `None` an der Kamera bedeutet weiterhin „die Anlage hat dazu nichts
  gesagt" — dann gilt die oertliche `config.yaml`.

Das „Später" darunter bleibt offen und wird davon nicht verstellt: ein Pairing-Code müsste
dieselbe Transaktion benutzen, nur mit einem anderen Auslöser.

### Später

Mögliches komfortableres Pairing:

- einmaliger Pairing-Code,
- QR-Code,
- Edge Node registriert sich gegen kurzlebiges Enrollment-Token,
- Cloud liefert Node-ID und langfristige Credentials.

Dies ist **kein MVP-Zwang**.

---

## 18a. PTZ-Relais fuer eine schwenkbare Edge-Kamera (WP-548)

**Nicht jede Edge-Kamera ist eine stille V4L2-Quelle.** Eine OBSBOT Tail Air (per
USB/UVC an diesem Pi, wie jede andere Edge-Kamera) laesst sich zusaetzlich schwenken,
neigen und zoomen — per VISCA-over-IP, einem eigenen Steuerkanal unabhaengig vom
Bild selbst. `motherplant_edge/ptz.py` reicht solche Befehle weiter.

**`remote_camera_id`, nicht zwingend `camera.id`.** PTZ gilt der Kamera-Zeile, die
`remote_camera_id` nennt — meist dieselbe wie `camera.id` dieser Dienst-Instanz (die
Kamera, die dieser Pi auch aufnimmt), aber als eigenes Feld, nicht als Annahme: eine
Verwechslung mit `camera.id` waere ein stiller, nie ausgeloester Befehl (so zuerst
gebaut, beim ersten Hardwaretest gefunden und korrigiert — Begruendung im Modulkopf
von `motherplant_edge/config.py::Config.remote_camera_id`).

**Derselbe Fernkonfig-Kanal wie beim Aufnahmetakt (ADR-0029):** `ptz_command`/
`ptz_command_requested_at` kommen additiv ueber
`GET /api/v1/ingest/cameras/{remote_camera_id}/config`, genauso wie `interval_minutes`
seit WP-547. Kein eigener Weckruf-Mechanismus: will die Anlage PTZ, fragt der Node
alle `fernkonfig.ABRUF_S_DRINGEND` (2 s) statt alle `ABRUF_S` (60 s) ab, solange
`stream_requested_until` der entfernten Kamera in der Zukunft liegt — **dasselbe Feld,
das die normale Live-Ansicht (ADR-0030) schon setzt**, kein neues.

**Die VISCA-Bytefolgen sind noch nicht an echter Hardware gegengeprueft.** Recherche zur
Tail Air fand zwei kursierende UDP-Kapselungsvarianten
und keine verbindliche Spezifikation; `ptz.py` folgt dem verbreiteten Sony-VISCA-Satz
und einer gaengigen Kapselung, mit genau dieser Einschraenkung im Modulkopf. Vor dem
ersten Einsatz: an der echten Kamera gegenpruefen, am besten mit einem Paketmitschnitt
der OBSBOT-App.

**Zwei Kameras auf einem Pi: zwei Dienst-Instanzen.** Das Installationsskript
(`scripts/install.sh`) richtet bisher nur eine einzige, fest benannte Instanz ein
(Dienst `motherplant-camera-edge`). Haelt ein Pi mehrere Kameras fuer verschiedene
Grows (z. B. eine normale Kamera per `camera_edge`/USB und zusaetzlich eine PTZ-faehige
wie die Tail Air), braucht die zweite Kamera eine eigene, manuell eingerichtete
Instanz — eigenes Verzeichnis `/etc/motherplant-camera-edge-<name>/`, eigene
Systemd-Unit (Kopie von `systemd/motherplant-camera-edge.service` mit angepasstem
`ExecStart`/`StateDirectory`/`ReadWritePaths`), aber **derselbe Node/Token** wie die
erste Instanz, da physisch derselbe Pi. Eine generische Mehr-Instanzen-Unterstuetzung
im Installer ist (Stand 01.11.) nicht gebaut — fuer den Einzelfall reicht die manuelle
Einrichtung.

### Nachtrag: SRT-Live-Video verworfen, zurueck zu USB/UVC

**Ein erster Anlauf schickte das Video der Tail Air per SRT direkt zu Hetzner**, am
Pi und am Backend vorbei (echtes Video statt rollierender Einzelbilder). Das erwies
sich am echten Heimanschluss als nicht stabil genug: trotz mehrfachem Latenz-Tuning
(SRT-Puffer auf 4000ms erhoeht) blieb wiederkehrender Paketverlust mit
mehrsekuendigen Verzoegerungsspitzen auf der Pi→Hetzner-Strecke bestehen, der Stream
brach ab. Auf Benutzerwunsch verworfen zugunsten der zuverlaessigeren, einfacheren
Loesung: die Kamera liefert jetzt wie jede andere Edge-Kamera per USB/UVC — kein
echtes Video mehr, dafuer ohne Abhaengigkeit von der Upload-Bandbreite. Details und
die vollstaendige Entscheidungsgeschichte: `docs/adr/0036-srt-statt-rtsp-fuer-ptz-kameras.md`.
Die PTZ-Faehigkeit war von diesem Umbau unberuehrt und bleibt bestehen.

---

## 19. Betrieb unter Raspberry Pi OS / Debian

Zielplattform zunächst:

```text
Raspberry Pi OS Lite 64-bit
```

bzw. kompatibles Debian ARM64.

### Systempakete

Mindestens:

```text
v4l-utils
ca-certificates
python3
```

Weitere Pakete nur bei tatsächlichem Bedarf.

### systemd

Service:

```text
motherplant-camera-edge.service
```

Eigenschaften:

- startet beim Boot,
- Restart bei Prozessabsturz,
- läuft als eigener unprivilegierter Benutzer,
- Mitgliedschaft in Gruppe `video`, falls erforderlich,
- Schreibzugriff nur auf eigenen State-/Spool-Pfad,
- kein Root-Betrieb im Normalfall.

Beispielhafte Service-Härtung:

```text
User=motherplant-edge
Group=motherplant-edge
SupplementaryGroups=video
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/motherplant-camera-edge
```

Die konkrete Unit muss gegen die real benötigten Device-/sysfs-Zugriffe getestet werden.

---

## 20. Netzwerkmodell

Der Raspberry Pi benötigt **keinen eingehenden Port aus dem Internet**.

Alle Kommunikation wird vom Edge Node zur Cloud aufgebaut.

```text
Raspberry Pi --HTTPS--> AutoFlower Cloud
```

Kein:

- Port Forwarding,
- öffentliches SSH,
- eingehender Cloud->Pi-Zwang,
- VPN-Zwang.

SSH bleibt ausschließlich eine lokale Administrationsmöglichkeit und ist nicht Teil des AutoFlower-Protokolls.

---

## 21. Retry-Strategie

Uploads müssen mit Backoff wiederholt werden.

Vorschlag:

```text
30 s
60 s
120 s
240 s
...
max. 30 min
```

Mit kleinem Jitter, damit viele Nodes nach einem Cloud-Ausfall nicht exakt gleichzeitig erneut senden.

Nicht erneut versuchen bei eindeutig permanenten Fehlern wie z. B.:

```text
401 invalid token
403 forbidden camera
413 image too large
```

Diese Fälle müssen in einen sichtbaren Fehlerzustand gehen.

Bei temporären Fehlern wie:

```text
Timeout
DNS failure
Connection refused
502
503
504
```

bleibt die Aufnahme im Spool und wird später erneut versucht.

---

## 22. Health / Heartbeat

Für den reinen Bildtransport ist ein Heartbeat nicht zwingend erforderlich, aber sehr sinnvoll.

Minimaler Heartbeat könnte melden:

```text
node_id
runtime_version
uptime
last_capture_at
last_upload_at
queued_images
spool_bytes
camera_connected
last_error
```

Intervall z. B. 5 Minuten.

Möglicher Endpoint:

```text
POST /api/v1/nodes/{node_id}/heartbeat
```

oder bestehende Node-Ingest-Struktur erweitern.

Die Cloud kann daraus anzeigen:

```text
Online
Letztes Bild vor 43 Minuten
3 Uploads warten
Kamera nicht gefunden
```

Heartbeat ist empfohlen, darf aber notfalls nach dem reinen Image-MVP folgen.

---

## 23. Logging

Lokales Logging über stdout/stderr und systemd journal.

Beispiele:

```text
camera discovered
capture started
capture completed
image queued
upload succeeded
upload deferred
camera missing
authentication rejected
spool limit reached
```

Nie loggen:

- Node Token,
- Authorization-Secrets,
- vollständige sensible Credentials.

Optional später strukturierte JSON-Logs.

---

## 24. Security

Mindestanforderungen:

### Edge

- unprivilegierter Service-User,
- nur nötige Device-Rechte,
- Token-Datei `0600`,
- TLS-Zertifikatsprüfung immer aktiv,
- keine Secrets in Logs,
- kein eingebauter Remote-Shell-Mechanismus,
- keine offenen HTTP-Ports für den MVP,
- Dependencies minimal halten.

### Cloud

- Node-Token prüfen,
- Tenant-Zuordnung serverseitig erzwingen,
- Kamera-Zuordnung prüfen,
- Dateigrößenlimit,
- Content-/Magic-Byte-Prüfung,
- Rate Limit pro Node,
- idempotenter Ingest,
- kein Vertrauen in Client-Dateinamen,
- sichere serverseitige Pfaderzeugung.

### Bilddaten

Dateinamen/Pfade werden serverseitig erzeugt.

Vom Client gelieferte Namen dürfen nie direkt als Storage-Pfad verwendet werden.

---

## 25. Updates der Edge-Runtime

MVP:

- Installation als Python-Paket oder klar versioniertes Bundle,
- Update manuell über Installer/Paket.

Später möglich:

- APT Repository,
- signierte Releases,
- kontrolliertes Auto-Update.

Automatische selbstständige Remote-Code-Ausführung soll nicht Teil des ersten MVP sein.

---

## 26. Entwicklungsprinzip: kein Code-Duplikat

Der vorhandene V4L2-Code soll nicht kopiert und unabhängig weiterentwickelt werden.

Wenn `drivers/camera_v4l2.py` aktuell zu stark an Backend-Klassen gekoppelt ist, soll die Hardwarelogik herausgelöst werden.

Mögliches Ziel:

```text
motherplant_camera/
├── v4l2.py
├── discovery.py
└── controls.py
```

Darauf bauen:

```text
Backend Camera Plugin
Camera Edge Runtime
```

Die konkrete Paketposition im Monorepo darf anhand der bestehenden Import-/Packaging-Struktur entschieden werden.

Entscheidend ist: **eine Wahrheit für V4L2-Verhalten**.

---

## 27. Cloud- und Local-Verhalten

### Local Mode

Bei einer vollständigen lokalen AutoFlower-Installation kann eine USB-Kamera weiterhin direkt am Local Hub hängen und durch den bestehenden V4L2-Treiber angesprochen werden.

```text
USB Camera -> Local Hub -> V4L2 Driver -> Media Pipeline
```

Dafür ist kein Edge Node erforderlich.

### Cloud Mode

Eine Cloud-Instanz hat keinen direkten Zugriff auf USB-Hardware beim Nutzer.

Dort übernimmt der Camera Edge Node:

```text
USB Camera -> Raspberry Pi Edge -> HTTPS -> Cloud Media Pipeline
```

Damit ist der Raspberry Pi Camera Edge Node primär ein **Cloud-Feature**.

---

## 28. Warum keine ESP32-Emulation

Der Raspberry Pi soll sich nicht künstlich als ESP32-Camera ausgeben.

Das würde:

- Hardwareklassen unnötig vermischen,
- Fähigkeiten des Pi verstecken,
- spätere Diagnose erschweren,
- Protokoll-/Firmware-Annahmen koppeln,
- eine falsche Abstraktion erzeugen.

Stattdessen teilen ESP32- und Pi-Kameras nur das gemeinsame logische Ziel:

```text
Bild + Kamera-ID + Aufnahmezeit + authentifizierter Node
```

Die Cloud normalisiert beide anschließend in dieselbe Media-Pipeline.

---

## 29. Warum zunächst kein generischer Edge Node

Es wäre verlockend, direkt Sensoren, GPIO, MQTT, Kameras, lokale AI und Aktorik in eine große Raspberry-Pi-Edge-Plattform zu packen.

Das soll ausdrücklich **nicht** passieren.

MVP-Scope:

> Camera Edge Node = USB-/UVC-Kamera + Capture + Spool + Upload.

Erst wenn ein realer zusätzlicher Use-Case entsteht, kann die Runtime modular erweitert werden.

---

## 30. Empfohlene Implementierungsphasen

### WP-EDGE-CAM-01 — Architektur und gemeinsamer V4L2-Core

Ziel:

- bestehende V4L2-Implementierung analysieren,
- Backend-Kopplungen identifizieren,
- wiederverwendbaren Kamera-Hardware-Core definieren,
- keine Regression im bestehenden Local-Camera-Betrieb.

Ergebnis:

- gemeinsam nutzbarer V4L2-Code,
- bestehender Backend-Treiber verwendet ihn weiterhin.

### WP-EDGE-CAM-02 — Cloud Image Ingest

Ziel:

- authentifizierten Image-Ingest implementieren,
- Node-/Tenant-/Camera-Zuordnung prüfen,
- JPEG validieren,
- bestehende Image-Storage-Pipeline verwenden,
- `capture_id` idempotent behandeln.

Ergebnis:

- ein externes Edge-Gerät kann ein Bild sicher in AutoFlower einspeisen.

### WP-EDGE-CAM-03 — Minimaler Raspberry-Pi-Agent

Ziel:

- Konfiguration lesen,
- Kamera erkennen,
- einzelnes Bild aufnehmen,
- lokal in Spool schreiben,
- Bild zur Cloud senden.

Noch ohne komplexe UI.

### WP-EDGE-CAM-04 — Scheduler und robuste Queue

Ziel:

- Intervallaufnahme,
- persistente Queue,
- Retry mit Backoff/Jitter,
- Reboot-Sicherheit,
- Speicherlimit.

### WP-EDGE-CAM-05 — systemd und Installer

Ziel:

- eigener Service-User,
- `video`-Rechte,
- Verzeichnisse,
- systemd Unit,
- Install-/Uninstall-Skript,
- Raspberry Pi OS Lite dokumentieren.

### WP-EDGE-CAM-06 — Health / Heartbeat

Ziel:

- Kamera-/Queue-/Upload-Zustand melden,
- Cloud kann Offline-/Fehlerzustand anzeigen.

### WP-EDGE-CAM-07 — Provisioning UX

Ziel später:

- Edge Node in Cloud anlegen,
- Kamera zuordnen,
- Token/Pairing nutzerfreundlich bereitstellen,
- ggf. Enrollment-Code statt manueller Config.

---

## 31. MVP

Ein MVP gilt als erfolgreich, wenn folgende Kette zuverlässig funktioniert:

```text
Logitech BRIO
      |
      v
Raspberry Pi 4
      |
      | jede Stunde
      v
JPEG Capture
      |
      v
persistenter lokaler Spool
      |
      | HTTPS + Node Token
      v
AutoFlower Cloud
      |
      v
reguläres Image in Media Storage + DB
      |
      +--> UI
      +--> Timeline
      +--> Timelapse
      +--> Vision / AI
```

---

## 32. MVP-Akzeptanzkriterien

### Kamera

- USB-/UVC-Kamera wird nach Reboot wiedergefunden.
- Capture liefert gültiges JPEG.
- konfigurierbare Auflösung funktioniert.
- Warm-up-Verhalten wird unterstützt.

### Scheduling

- stündliche Aufnahme läuft mindestens 24 Stunden ohne manuellen Eingriff.
- Reboot unterbricht den Zeitplan nicht dauerhaft.

### Offline

- Internet kann mehrere Stunden ausfallen.
- Bilder werden lokal behalten.
- nach Wiederkehr des Netzes werden sie automatisch hochgeladen.
- `captured_at` bleibt der ursprüngliche Aufnahmezeitpunkt.

### Idempotenz

- derselbe `capture_id`-Upload erzeugt maximal einen logischen Bilddatensatz.

### Security

- falsches Token -> Upload abgelehnt.
- Node eines anderen Tenants -> fremde Kamera nicht beschreibbar.
- Token erscheint nicht im Log.
- Edge-Service läuft nicht als Root.

### AutoFlower-Integration

- Edge-Bild erscheint als normales Bild im bestehenden System.
- kein separates Edge-Image-Modell nötig.
- Timelapse/Timeline können das Bild verwenden.
- Vision-/AI-Pipeline kann das Bild verwenden.

---

## 33. Tests

### Unit Tests Edge

- Config Parsing,
- Queue Persistenz,
- Retry-Klassifikation,
- Backoff,
- Spool Limits,
- Idempotency-ID-Erzeugung,
- Metadaten.

### Unit Tests Backend

- Node Auth,
- Tenant Isolation,
- Camera Ownership,
- ungültiges Bild,
- zu große Datei,
- doppelte `capture_id`,
- plausibler/ungültiger Timestamp.

### Integration Tests

- Fake JPEG -> Edge Uploader -> API -> Image DB/Storage,
- Netzwerkfehler -> Spool -> späterer Erfolg,
- verlorene HTTP-Antwort -> Retry -> keine Duplikate.

### Hardware Test

Mindestens eine reale Referenzkombination:

```text
Raspberry Pi 4
Raspberry Pi OS Lite 64-bit
Logitech BRIO
```

Testfälle:

- Reboot,
- USB umstecken,
- Kamera beim Start nicht angeschlossen,
- Kamera später anschließen,
- WLAN-/LAN-Ausfall,
- Cloud-Ausfall,
- volle/fast volle Spool-Partition.

---

## 34. Offene Designfragen

Vor Implementierung endgültig entscheiden:

1. Exakter API-Pfad für Image Ingest.
2. `multipart/form-data` vs. Raw JPEG + Metadata Headers.
3. Wo der wiederverwendbare V4L2-Core im Monorepo liegt.
4. Ob Scheduling ausschließlich lokal konfiguriert oder früh von der Cloud gesteuert wird.
5. Ob Heartbeat schon MVP oder direkt danach ist.
6. Maximal erlaubte Bildgröße in der Cloud.
7. Default-Auflösung für bekannte BRIO-Hardware.
8. Verhalten bei dauerhaft vollem Spool.
9. Packaging: venv/Python package, `.deb` oder anderer Installer.
10. Wie Edge-Runtime-Versionen in der Cloud sichtbar gemacht werden.

Keine dieser Fragen ändert das Grundmodell.

### Stand 2026-09-07 (WP-215 und WP-216)

Entschieden und gebaut — die Begründung steht jeweils im Code, nicht hier:

| # | Entschieden als | Wo |
|---|-----------------|-----|
| 1 | `POST /api/v1/ingest/cameras/{camera_id}/images`, `…/nodes/{node_id}/heartbeat` | `backend/api/v1/ingest.py`, `edge/…/uploader.py` |
| 2 | `multipart/form-data` | beide Seiten, je ein Test darauf |
| 3 | `libs/motherplant-camera` | WP-215 |
| 5 | MVP — der Heartbeat ist gebaut | `ingest.ingest_heartbeat` |
| 7 | 3840×2160 | WP-215 |
| 9 | venv plus Installer | `edge/camera-node/scripts/install.sh` |
| 10 | `Node.extra["edge"]["runtime_version"]`, **nicht** `Node.firmware_version` | `ingest.ingest_heartbeat` |

**Weiter offen:** 4 (Scheduling bleibt vorerst lokal), 6 (`MOTHERPLANT_MAX_IMAGE_MB` steht
auf 10; eine 4K-Aufnahme der BRIO ist ~750 kB — zu entscheiden erst mit mehreren Kameras je
Instanz und dann zusammen mit dem Plattenplatz), 8 (Verhalten bei dauerhaft vollem Spool ist
gemeldet, aber nicht abgeräumt).

---

## 35. Leitentscheidungen

Diese Punkte sind als Architekturvorgabe zu behandeln, solange kein ADR sie bewusst ändert:

1. **Monorepo:** Edge-Runtime bleibt zunächst im bestehenden `AutoFlower`-Repository.
2. **Eigenständige Runtime:** Der Pi führt nicht den vollständigen AutoFlower-Stack aus.
3. **Cloud-Fokus:** Camera Edge ist primär für Cloud-Betrieb gedacht.
4. **Kein ESP32-Fake:** Raspberry Pi wird nicht als ESP32 emuliert.
5. **Gemeinsame Media-Welt:** Edge-Bilder werden reguläre AutoFlower Images.
6. **Bestehende Node-Auth:** `X-Node-Id` + `X-Node-Token` wiederverwenden.
7. **Tenant Isolation serverseitig:** Nie Tenant-Zuordnung vom Client vertrauen.
8. **Offline first:** Aufnahme darf bei Netzproblemen nicht verloren gehen.
9. **Idempotenter Upload:** Retry darf keine Bildduplikate erzeugen.
10. **Eine V4L2-Implementierung:** Hardwarecode nicht duplizieren.
11. **Kleiner MVP:** zunächst ausschließlich USB/UVC-Kamera, JPEG, Scheduler, Queue, Upload.
12. **Keine eingehenden Ports:** Kommunikation Edge -> Cloud.

---

## 36. Zielbild nach dem MVP

```text
                         MOTHERPLANT CLOUD
                              |
              +---------------+---------------+
              |                               |
              |                               |
        Telemetry Ingest                 Image Ingest
              ^                               ^
              |                               |
       ESP32 / M5Stack                +-------+-------+
       Sensor Nodes                   |               |
                                      |               |
                                  ESP32 Cam      Raspberry Pi
                                  / CamS3        Camera Edge
                                                      |
                                                      v
                                                 USB / UVC Cam
```

Damit unterstützt AutoFlower zwei sinnvolle Kamera-Klassen:

### Standard

```text
ESP32-/M5Stack-Kamera
```

- günstig,
- kompakt,
- geringer Stromverbrauch,
- direktes WLAN-Gerät.

### Advanced Vision

```text
Raspberry Pi + hochwertige USB-Kamera
```

- bessere Bildqualität,
- bessere Kamera-Controls,
- lokale Persistenz,
- robuste Cloud-Anbindung,
- bessere Basis für hochwertige AI-/Langzeitanalyse.

Beide enden in derselben AutoFlower-Media-Pipeline.

---

## 37. Auftrag an den implementierenden Agenten

Vor dem Schreiben von neuem Code zuerst bestehende Implementierung und Architektur lesen, insbesondere:

```text
drivers/camera_v4l2.py
backend/media/camera.py
backend/media/capture.py
backend/media/models.py
backend/media/storage.py
backend/media/scheduler.py
backend/media/vision.py
backend/api/v1/cameras.py
backend/api/node_auth.py
backend/devices/
docs/ARCHITECTURE.md
docs/CLOUD.md
docs/SPEC.md
```

Danach:

1. prüfen, welche vorhandenen Komponenten direkt wiederverwendbar sind,
2. unnötige Parallelimplementierungen vermeiden,
3. API-/Tenant-/Security-Grenzen vor dem Edge-Code sauber festlegen,
4. Implementierung in kleine Work Packages teilen,
5. für jede neue öffentliche Schnittstelle Tests schreiben,
6. Hardwarefehler und Netzwerkausfälle als Normalfall behandeln,
7. keine zusätzliche Komplexität außerhalb des beschriebenen Camera-MVP einführen.

Die wichtigste Produktregel lautet:

> Der Nutzer soll den Raspberry Pi mit Kamera einmal einrichten und danach vergessen können. Eine stündliche Aufnahme muss auch bei Reboots, USB-Neunummerierung und temporären Netzausfällen zuverlässig in der Cloud ankommen.
