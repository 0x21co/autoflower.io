# AutoFlower

**Grow Operating System** — eine lokal betreibbare Plattform, die Sensoren, Geräte,
Automatisierung, Datenanalyse und KI für den Indoor-Anbau in einer Oberfläche zusammenführt.

> **Status: frühes Projekt, in Entwicklung.** AutoFlower wird von einer Einzelperson
> entwickelt und im Eigenbetrieb eingesetzt. Es gibt keine Versionszweige mit Langzeitpflege
> und keine Gewährleistung. Die Software schaltet echte Geräte (Licht, Lüftung, Heizung):
> Schutz vor Überhitzung, Überstrom und Wasserschäden gehört in die Hardware, nicht allein in
> die Regelung. Siehe [`SECURITY.md`](SECURITY.md).

AutoFlower ist kein Grow-Controller mit Grenzwerten. Es überwacht den Grow vollständig,
speichert alles langfristig, erkennt Zusammenhänge, prognostiziert Zustände, schlägt
Verbesserungen vor und kann — innerhalb definierter Sicherheitsgrenzen — selbstständig
gegensteuern. Jede Entscheidung wird begründet und protokolliert.

*English in short:* AutoFlower is a local-first platform for indoor-grow monitoring and
automation (sensors, devices, rules, PID control, forecasts, audit log) built with FastAPI,
TimescaleDB, MQTT and Next.js, with ESP32 nodes and a full simulation mode that needs no
hardware. Most documentation is currently in German. Licensed under AGPL-3.0.

## Prinzipien

- **Local First** — die Kernfunktion läuft ohne Cloud und ohne Internet.
- **Hardware-agnostisch** — ESP32, MQTT, Shelly, Smart Plugs, 0–10 V, PWM, Relais und
  Hersteller-APIs, alles über Treiber.
- **Explainable Automation** — jede automatische Änderung nennt Grund, Messwerte, Prognose und
  Confidence.
- **Progressive Autonomy** — sechs Autonomie-Level von "nur Monitoring" bis "Full Autopilot".
  Der Benutzer entscheidet, wie viel Kontrolle die KI bekommt.
- **Safety first** — zwischen KI und Hardware liegt immer die Safety Policy Engine.
- **Simulation Mode** — die komplette Plattform läuft ohne echte Hardware.

## Autonomie-Level

| Level | Name | Verhalten |
|-------|------|-----------|
| 0 | Monitoring | nur messen und speichern |
| 1 | Insights | KI beschreibt erkannte Muster |
| 2 | Recommendations | KI schlägt Änderungen vor (Accept / Ignore) |
| 3 | Approval Automation | KI erzeugt Aktionen, Ausführung nach Approve |
| 4 | Guarded Autopilot | KI handelt selbst innerhalb erlaubter Bereiche |
| 5 | Full Autopilot | System steuert selbstständig; Benutzer setzt Ziele und Grenzen |

Die ausführliche Anleitung steht im
[Benutzerhandbuch](docs/BENUTZERHANDBUCH.md#die-autonomiestufen-0-bis-5-im-detail).

## Was es kann

Der Regelkreis: `Messwert → Kennzahl → Regel → Safety Policy → Gerät → Audit-Eintrag`.

- **Überwachung:** stimmen die Werte gerade? Sollbereich, Anteil im Soll, Trend und Alarme
  (lokal, Webhook, E-Mail, Telegram).
- **AI-Modus:** Wachstumsphase wählen, die Anlage erzeugt daraus lesbare Regeln, geführt über die
  VPD. Unterhalb von Level 3 läuft er trocken, ohne etwas zu schalten.
- **Regelung:** Rule Engine mit erzwungener Hysterese, PID-Regler, Lichtpläne mit Rampen.
- **Analyse:** Prognose für 15/30/60 Minuten, Auffälligkeiten, Vorschläge mit Wirkungsmessung,
  grow-spezifischer Digital Twin.
- **Daten:** Timeline mit Notizen und Bildern, Timelapse, Energie, Kosten, Grow-Report,
  Vergleich von Grows und Experimenten, Export (CSV, NDJSON, ZIP, PDF).
- **Betrieb:** Backups mit Rückspiel-Test und Verschlüsselung (NAS, S3), TLS, lokale Anmeldung mit
  Rollen, Home-Assistant-Anbindung, signierte Firmware-Updates, Plugin-System.
- **ESP32-Nodes** mit Fallback-Profil, wenn der Hub ausfällt.

Alles Weitere, einschließlich der Grenzen, steht in [`docs/FEATURES.md`](docs/FEATURES.md).

## Stack

Python · FastAPI · PostgreSQL + TimescaleDB · MQTT/Mosquitto · Next.js · Docker Compose ·
ESP32-Firmware. Referenz-Hub: Raspberry Pi 4/5 oder ein kleiner PC.

## Loslegen (Simulationsmodus, keine Hardware nötig)

Voraussetzung ist Docker mit Compose.

```bash
git clone https://github.com/0x21co/autoflower.io.git
cd autoflower.io
docker compose -f docker/docker-compose.yml up -d
```

Das startet TimescaleDB, MQTT-Broker, Backend und Oberfläche. Das Schema legt das Backend beim
Start selbst an (ADR-0023). Danach **einmalig** die Stammdaten einspielen; der Befehl ist
idempotent:

```bash
docker compose -f docker/docker-compose.yml exec backend python -m core.seed
```

- Oberfläche: <http://localhost:3000> (Einrichtung unter `/setup`)
- API-Dokumentation: <http://localhost:8000/docs>

Einen simulierten Grow-Tag durchspielen:

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off
```

Für den Betrieb mit echter Hardware: [`DEPLOY.md`](DEPLOY.md) und
[`docs/BETRIEB.md`](docs/BETRIEB.md). Die Vorgabe ist bewusst offen (keine Anmeldung, MQTT
anonym), weil sie für eine Box im Heimnetz gedacht ist. Für alles andere ist `SECURITY.md`
der Einstieg.

## Aufbau

```
backend/     modularer Monolith (api, core, devices, sensors, automation, analytics, ai, tests)
frontend/    Next.js PWA
firmware/    ESP32 Grow Nodes
drivers/     Geräte-Treiber (ausschliesslich hier)
docker/      Compose-Stack
docs/        Spezifikation, Architektur, Betrieb, Entscheidungen (ADR)
simulations/ Szenarien für den Simulationsmodus
examples/    Beispiel-Konfigurationen und Plugins
```

## Dokumentation

| Datei | Inhalt |
|-------|--------|
| [`docs/BENUTZERHANDBUCH.md`](docs/BENUTZERHANDBUCH.md) | für Betreiber: Installation bis Betrieb, jede Oberflächen-Seite erklärt |
| [`docs/BETRIEB.md`](docs/BETRIEB.md) | Installieren, aktualisieren, Backups, Wiederherstellung |
| [`docs/FEATURES.md`](docs/FEATURES.md) | Funktionsumfang und Grenzen im Detail |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Architektur und Modulgrenzen |
| [`docs/SPEC.md`](docs/SPEC.md) | fachliche Spezifikation |
| [`docs/adr/`](docs/adr/) | getroffene Architekturentscheidungen |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Entwickeln, Testen, Simulieren |
| [`docs/MQTT.md`](docs/MQTT.md) | Topic-Schema und Nutzlasten zwischen Hub und Nodes |
| [`docs/STATUS.md`](docs/STATUS.md) | aktueller Arbeitsstand |
| [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | Änderungen |
| [`docs/OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) | offene Punkte |

## Mitarbeit

Beiträge sind willkommen, siehe [`CONTRIBUTING.md`](CONTRIBUTING.md). Sicherheitslücken bitte
nach [`SECURITY.md`](SECURITY.md) melden. Das Projekt lässt sich auch mit KI-Agenten bearbeiten;
die Regeln dafür stehen in [`CLAUDE.md`](CLAUDE.md).

## Lizenz

AutoFlower steht unter der [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0).
Wer eine veränderte Version als Dienst im Netz anbietet, muss den Quellcode dieser Version den
Nutzern zur Verfügung stellen. Lizenzen der verwendeten Bibliotheken:
[`THIRD_PARTY.md`](THIRD_PARTY.md).
