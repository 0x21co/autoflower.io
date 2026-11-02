# AutoFlower Camera Edge Node

Eine eigenständige Runtime für einen Raspberry Pi: sie betreibt eine lokale USB-/UVC-Kamera,
nimmt nach Zeitplan auf, puffert lokal und lädt authentifiziert in die AutoFlower-Cloud.

Das Briefing dazu ist [`docs/CAMERA_EDGE_NODE.md`](../../docs/CAMERA_EDGE_NODE.md); alle
Paragraphenverweise im Code und in dieser Datei zeigen dorthin.

```text
USB-Kamera
    |
    v
Raspberry Pi   --HTTPS + X-Node-Token-->   AutoFlower Cloud
(dieses Paket)                             reguläres Image, Timeline, Timelapse, Vision
```

## Was er nicht ist

Kein vollständiger AutoFlower-Server, kein Local Hub, keine ESP32-Emulation (§3, §28). Kein
Backend, keine Datenbank, kein Frontend, keine Grow-Logik, keine Automation, keine AI, kein
MQTT-Broker, keine Sensorik, keine GPIO-Aktorik (§7.2).

Er öffnet **keinen Port** (§20). Alle Verbindungen gehen vom Pi zur Cloud.

## Installieren

Auf dem Pi, aus einem Checkout des Repositories:

```bash
sudo edge/camera-node/scripts/install.sh
```

Das Skript ist beliebig oft ausführbar und damit auch das Update (§25). Eine bestehende
Konfiguration und ein bestehender Token werden **nie** überschrieben.

Danach, in dieser Reihenfolge:

```bash
# 1. Kamera-Kennung ablesen — nicht /dev/video0 eintragen (§8)
/opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --cameras

# 2. /etc/motherplant-camera-edge/config.yaml anpassen:
#    cloud.url, cloud.node_id, camera.id, camera.device_key

# 3. Token ablegen (0600, §24)
sudo install -m 0600 -o motherplant-edge -g motherplant-edge /dev/stdin \
  /etc/motherplant-camera-edge/node-token

# 4. Prüfen, ohne aufzunehmen
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --check

# 5. Ein Testbild und ein Upload
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --once

# 6. Starten
sudo systemctl start motherplant-camera-edge
journalctl -u motherplant-camera-edge -f
```

In AutoFlower müssen vorher Node, Node-Token, Kamera und die Zuordnung Kamera → Node
angelegt sein (§18 Phase 1). **Das ist ein Klick und keine Handarbeit** (WP-218): in der
Oberfläche unter **Knoten → Kamera-Knoten (Raspberry Pi)**. Dort entstehen alle vier Dinge
zusammen, und die Seite zeigt danach den Zugangsschlüssel und genau den YAML-Ausschnitt, der
in Schritt 2 oben gebraucht wird.

**Der Zugangsschlüssel steht dort genau einmal.** Er ist nicht gespeichert (in der Datenbank
liegt nur ein Hash, ADR-0008) und nicht noch einmal abrufbar; wer ihn verliert, richtet den
Knoten neu ein und macht den alten damit ungültig.

## Wie er sich verhält

| Lage | Verhalten |
|------|-----------|
| Kamera nicht angeschlossen | Dienst läuft weiter, meldet `camera_connected: false` (§33) |
| Kamera umgesteckt | wird über ihre Kennung wiedergefunden, nicht über den Pfad (§8) |
| Internet weg | Aufnahmen bleiben in der Warteschlange, Wiederholung mit wachsendem Abstand (§11, §21) |
| Antwort verloren, Bild aber angekommen | dieselbe `capture_id` beim zweiten Versuch — kein Duplikat (§12) |
| Token falsch, Kamera fremd, Bild zu groß | kein Wiederholen, sichtbarer Fehlerzustand, **Bild bleibt liegen** (§21) |
| Warteschlange am Limit | Aufnahme wird verworfen und **gemeldet**, das Wurzeldateisystem läuft nicht voll (§11.3) |
| Neustart / Reboot | Warteschlange und Zeitplan überleben (§11.2, §32) |

`captured_at` entsteht bei der Aufnahme und wird beim späteren Upload **nie** neu erzeugt
(§13) — sonst läge ein nachgeholtes Bild in der Timeline falsch.

## Ohne Kamera entwickeln

```yaml
camera:
  driver: simulation
```

Erzeugt echte JPEGs (dasselbe Bandmotiv wie `drivers/camera_simulation.py`) und geht durch
denselben Spool und denselben Upload wie eine echte Aufnahme — Spec §49, CLAUDE.md §3a.

## Module

| Modul | Aufgabe |
|-------|---------|
| `config` | die YAML unter `/etc`, Token aus eigener Datei mit `0600` (§17, §24) |
| `capture` | eine Aufnahme über den gemeinsamen Kern `motherplant_camera` (§26) |
| `simulation` | Kamera ohne Hardware, mit eigenem Baseline-JPEG-Erzeuger |
| `scheduler` | wann aufgenommen wird — reboot-fest, mit Nachtruhe (§10) |
| `spool` | die persistente Warteschlange und ihre Grenzen (§11) |
| `uploader` | Upload, Fehlereinordnung, Zurückweichen mit Streuung (§14, §21) |
| `health` | der Zustand für den Heartbeat (§22) |
| `main` | die Schleife und der Aufruf (§7) |

**Das V4L2-Wissen steht nicht hier**, sondern in [`libs/motherplant-camera`](../../libs/motherplant-camera)
— dasselbe Paket benutzt der Backend-Treiber `drivers/camera_v4l2.py` am Local Hub. Eine
Wahrheit für V4L2-Verhalten (§26).

## Tests

Kein Docker, keine Datenbank, keine Kamera nötig:

```bash
cd edge/camera-node
python3 -m venv --system-site-packages .venv && .venv/bin/pip install pytest ruff mypy pyyaml types-PyYAML
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
MYPYPATH=".:../../libs/motherplant-camera" .venv/bin/mypy motherplant_edge
```

Die Integrationstests fahren gegen einen echten `http.server` auf dem Rechner — ein
nachgebautes `urlopen` hätte genau die Schicht ersetzt, um die es geht.

`types-PyYAML` gehört dazu, sonst meldet `mypy` die Konfiguration als untypisierten Import.
Und wer `libs/motherplant-camera` anfasst, prüft mit **`ruff==0.8.6`** nach: das ist die
Fassung, die im Backend-Container läuft (`backend/requirements-dev.txt`), und sie urteilt an
mehreren Stellen anders als eine neuere. Der Kern wird von beiden Seiten geprüft — wie das
Gate nachzustellen ist, steht in `docs/STATUS.md`.

## Entfernen

```bash
sudo edge/camera-node/scripts/uninstall.sh          # Programm und Dienst
sudo edge/camera-node/scripts/uninstall.sh --alles  # auch Konfiguration und Bilder
```

Ohne `--alles` bleiben Konfiguration, Token und noch nicht hochgeladene Aufnahmen liegen.
