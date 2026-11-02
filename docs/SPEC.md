# AutoFlower — Fachliche Spezifikation

> Quelle: Original-Vision des Auftraggebers, übernommen mit Abschnittsnummern.
> Diese Datei ist die **fachliche Referenz**. Arbeitspakete
> verweisen auf die Abschnittsnummern hier. Nicht komplett lesen — nur die
> referenzierten Abschnitte.
>
> **Status: vollständig** — §1–§76 vollständig übernommen (Stand 2026-08-26), dazu §77
> als Nachtrag aus dem echten Betrieb (2026-08-29, [ADR-0019](adr/0019-bildgestuetzte-ai-auswertung.md)).
> §1–§76 bleiben davon unverändert.

## 1. Vision

Lokal betreibbares **Grow Operating System**, das Sensoren, Geräte, Automatisierung,
Datenanalyse und KI in einer Oberfläche zusammenführt. Unterschied zum klassischen
Grow-Controller: es reagiert nicht nur auf feste Grenzwerte.

Das System soll:
- den Grow vollständig überwachen
- alle relevanten Daten langfristig speichern
- Zusammenhänge erkennen
- Probleme frühzeitig identifizieren
- Verbesserungsvorschläge machen
- zukünftige Zustände prognostizieren
- auf Wunsch automatisch Gegenmaßnahmen einleiten
- Entscheidungen vollständig erklären und protokollieren

**Langfristiges Ziel:** Der Benutzer definiert Bedingungen und Ziele. Die Plattform
entscheidet innerhalb definierter Sicherheitsgrenzen selbstständig, wie Licht, Klima,
Bewässerung und weitere Geräte gesteuert werden.

## 2. Produktprinzipien

**Local First** — Kernfunktion ohne Cloud und ohne Internet. Internet/Cloud sind
optionale Erweiterungen für: Remote-Zugriff, Backups, Push-Benachrichtigungen,
größere AI-Modelle, Multi-Site-Verwaltung, Community-Daten, SaaS-Funktionen.
Fällt das Internet aus, läuft der Grow weiter.

**Hardware-agnostisch** — keine Herstellerabhängigkeit. Über Treiber unterstützt:
ESP32, MQTT, ESPHome, Modbus, Zigbee, Z-Wave, Shelly, Tasmota, 0–10 V, PWM,
Relais, Smart Plugs, herstellerspezifische APIs.

**Explainable Automation** — jede automatische Änderung ist nachvollziehbar:

```
19:43:27
Exhaust Fan          42 % -> 51 %
Reason:              Humidity rising faster than expected.
Current RH:          62.4 %
Target RH:           58 %
Rate:                +1.8 % / 10 min
Predicted RH 30 min: 66.1 %
Automation:          Climate Autopilot
Confidence:          91 %
```

**Progressive Autonomy** — AI bekommt nicht sofort volle Kontrolle.

## 3. Autonomie-Level

| Level | Name | Verhalten |
|-------|------|-----------|
| 0 | Monitoring | nur messen und speichern; keine Empfehlungen, keine Steuerung |
| 1 | Insights | AI analysiert Daten, beschreibt Muster |
| 2 | Recommendations | AI schlägt Änderungen vor; Benutzer: Accept / Ignore |
| 3 | Approval Automation | AI erzeugt konkrete Aktionen; Ausführung erst nach Approve/Reject |
| 4 | Guarded Autopilot | AI handelt selbst innerhalb definierter Wertebereiche |
| 5 | Full Autopilot | System steuert weitgehend selbstständig; Benutzer setzt Zielwerte, Bereiche, Phase, Prioritäten, Sicherheitsgrenzen |

Level-1-Beispiel: "Die Luftfeuchtigkeit steigt regelmäßig innerhalb der ersten 45
Minuten nach Abschalten des Lichts." / "Die Abluft läuft durchschnittlich 78 % der
Zeit oberhalb von 70 % Leistung."

Level-2-Beispiel: "Empfehlung: Abluft bereits 15 Minuten vor Lights-Off um 10 % erhöhen."

Level-3-Beispiel: Proposed action — Exhaust 45 % -> 55 %, Duration 30 minutes,
Reason: Predicted humidity spike. [Approve] [Reject]

Level-4-Beispiel: Exhaust allowed range 30–75 %, Humidifier 0–40 %, Light 60–100 %.

## 4. Gesamtsystem — fünf logische Ebenen

```
User Interface        Dashboard / App / PWA / API
Intelligence Layer    AI / Prediction / Optimization / Recommendations / Anomaly Detection
Automation Engine     Rules / PID / Schedules / Safety
Hardware Abstraction  Drivers / Devices / Sensors
Physical Hardware     ESP32 / Sensors / Lights / Fans
```

## 5. Hardware-Architektur — Central Hub

Referenzplattform: Raspberry Pi 4 oder 5. Aufgaben: Backend, Datenbank,
Automationsengine, AI-Services, MQTT Broker, Webserver, Device Registry, API,
Datenanalyse.

## 6. Sensor Nodes

Sensoren nicht mit langen Kabeln direkt am Pi, sondern:

```
Sensor -> ESP32 Node -> Wi-Fi/Ethernet -> MQTT -> Central Hub
```

Jeder ESP32 ist ein **Grow Node**. Beispiel:
- Grow Node #1, Location Canopy: Temperature, Humidity, Light, CO2, Leaf Temperature
- Grow Node #2, Location Root Zone: Temperature, Substrate moisture, Water temperature, EC, pH

## 7. Unterstützte Sensor-Typen

Sensoren werden als **generische Messquellen** behandelt.

Kern: Lufttemperatur, relative Luftfeuchtigkeit, CO2, Licht, Substratfeuchtigkeit,
Blatt-/Oberflächentemperatur, Wassertemperatur, Tankfüllstand, Stromverbrauch,
Leistungsaufnahme.

Optional: Luftdruck, VOC, Luftgeschwindigkeit, Gewicht, Durchfluss, pH, EC,
Wasserverbrauch, Leckagesensor, Türsensor, Kameras.

Das Datenmodell darf **nicht** fest auf diese Sensoren beschränkt sein. Neue
Sensor-Typen müssen über Plugins hinzugefügt werden können.

## 8. Aktoren

Jedes steuerbare Gerät ist ein **Actuator**: Lampe, Abluft, Umluft, Luftbefeuchter,
Entfeuchter, Heizung, Klimaanlage, Bewässerungspumpe, Ventil, CO2-System.

Steuerungsmethoden: ON/OFF, 0–100 %, PWM, 0–10 V, device-specific command.

## 9. Device Driver Architecture

Geräte werden **nicht** direkt in der Automationslogik programmiert.

```
Device
 ├── MQTTDriver      ├── ModbusDriver
 ├── ESPHomeDriver   ├── PWMDriver
 ├── ShellyDriver    ├── Analog10VDriver
 ├── TasmotaDriver   ├── RelayDriver
 └── VendorDriver
```

```typescript
interface DeviceDriver {
    connect(): Promise<void>;
    getState(): Promise<DeviceState>;
    setState(state: DeviceState): Promise<void>;
    getCapabilities(): DeviceCapabilities;
    healthCheck(): Promise<DeviceHealth>;
}
```

Capabilities-Beispiel:
```json
{ "power": true, "dimming": true, "minOutput": 0, "maxOutput": 100,
  "telemetry": true, "powerMeasurement": true }
```

## 10. Device Registry

Alle Geräte werden zentral registriert.

```yaml
device:
  id: exhaust-main
  name: Main Exhaust
  type: exhaust
  zone: canopy
  driver:
    type: mqtt
    node: node-01
    channel: 2
  limits:
    minimum: 20
    maximum: 100
```

Die Plattform kennt damit: Gerät, Position, Fähigkeiten, Treiber, Grenzen, aktuellen Zustand.

## 11. Grow-Konzept

Ein **Grow** ist ein eigenes Objekt:

```
Grow
 ├── Plant        ├── Automation
 ├── Environment  ├── Measurements
 ├── Devices      └── AI Analysis
 ├── Sensors
 ├── Timeline
 ├── Events
```

Attribute: Name, Startdatum, Pflanzenanzahl, Genetik/Varietät (optional), Medium,
Containergröße, Wachstumsphase, Lichtplan, Zielparameter, Notizen, Bilder, Kosten,
Energieverbrauch, Bewässerungsereignisse.

## 12. Grow Phases

Frei konfigurierbare Phasen, z. B. Seedling, Vegetative, Transition, Flower,
Late Flower, Drying. Jede Phase kann eigene Zielbereiche haben.

```yaml
phase:
  name: flowering
  targets:
    temperature: { min: 22, target: 25, max: 28 }
    humidity:    { min: 45, target: 55, max: 62 }
```

**Wichtig:** Zielwerte dürfen nicht hart im Code stehen — sie werden als
**Grow Profile** gespeichert.

## 13. Grow Profiles

Profile erstellen, importieren, exportieren. Beispiel: "Indoor Soil, 60×60, 200 W LED"
mit Environment-, Lighting-, Climate- und Irrigation-Profile. Später zwischen
Benutzern teilbar.

## 14. Telemetrie

Jeder Sensorwert wird mit Metadaten gespeichert:

```json
{ "timestamp": "2026-09-14T14:42:17Z", "grow_id": "grow-001",
  "sensor_id": "canopy-temp-01", "type": "temperature",
  "value": 25.4, "unit": "celsius", "quality": 0.98 }
```

Messintervall konfigurierbar. Beispiele: Temperature 10 s, Humidity 10 s, CO2 30 s,
Power 5 s, Soil 60 s.

## 15. Time-Series Database

TimescaleDB oder InfluxDB. **Empfehlung: PostgreSQL + TimescaleDB** — eine Datenbank
hält gleichzeitig relationale Daten, Time-Series, JSON, Events, Benutzer und
Grow-Konfiguration.

## 16. Event-System

Neben Messwerten existieren **Events**: Plant watered, Light changed,
Sensor disconnected, Door opened, Grow phase changed, AI recommendation created,
Automation triggered, Device failed, User added note, Photo captured.

```json
{ "type": "irrigation", "timestamp": "...", "grow_id": "...",
  "amount_ml": 2200, "source": "manual" }
```

## 17. Automationsengine

Zunächst **unabhängig von AI** und **deterministisch**.

Einfach: `IF humidity > 65 % THEN exhaust = 70 %`

Komplex:
```
IF   humidity > 62 %
AND  lights = OFF
AND  humidity_trend > +1 % / 10 min
THEN exhaust += 10 %
```

## 18. Rule Engine

Regeln bestehen aus: Trigger, Conditions, Actions, Constraints, Cooldown, Priority.

```yaml
automation:
  name: humidity-control
  trigger:    { sensor: humidity, above: 62 }
  conditions: { phase: flowering }
  action:     { device: exhaust-main, output: 70 }
  cooldown:   300
  priority:   high
```

## 19. Hysterese

Häufiges Ein-/Ausschalten muss verhindert werden.

Richtig: Humidifier ON < 52 %, OFF > 57 %.
Falsch: ON < 55, OFF > 55.

## 20. PID-Regelung

Für kontinuierlich regelbare Geräte. Beispiel: Target 25.0 °C, Current 26.2 °C,
Controller output Exhaust 47 %.

PID-Konfiguration: Kp, Ki, Kd, minimum, maximum, sample interval.
Automatisches PID-Tuning kann später ergänzt werden.

## 21. Derived Metrics

Aus Rohdaten berechnet: VPD, Leaf VPD, Temperaturgradient, Feuchtigkeitstrend,
CO2-Trend, Energieverbrauch pro Tag, Wasserverbrauch, Geräte-Laufzeit,
durchschnittliche Lüfterleistung, Stabilität, Klimaabweichung.

```
Climate Stability Score
Temperature 93 %   Humidity 88 %   VPD 91 %   Overall 90.7 %
```

## 22. Zones

Ein Grow kann mehrere Zonen besitzen: Canopy, Root Zone, Intake, Exhaust, Room,
Water Tank. Dadurch vergleichbar:

```
Room 21.4 °C   Intake 21.9 °C   Canopy 25.2 °C   Exhaust 25.8 °C
```

## 23. Dashboard

```
GROW #001   DAY 47   FLOWER DAY 19

Environment                 Targets
Temperature  25.2 °C        Temperature  25.0 °C
Humidity     57.8 %         Humidity     57.0 %
VPD          1.29           VPD          1.30
CO2          618 ppm

Devices                     Status
Light        82 %           Climate stable
Exhaust      47 %           No warnings
Circulation  60 %
Humidifier   12 %

AI
Predicted humidity: +3.1 % within 45 min
Recommendation: Increase exhaust before lights off
```

## 24. Charts

Zeiträume: 1 h, 6 h, 24 h, 7 d, 30 d, Entire Grow.

Übereinander darstellbar: Temperatur, RH, VPD, CO2, Licht, Geräteausgänge, Energie,
Bewässerung, Ereignisse. AI-Aktionen werden als Marker eingezeichnet, damit sichtbar
wird, ob eine Aktion gewirkt hat.

## 25. Grow Timeline

```
DAY 1   Grow started
DAY 4   First irrigation
DAY 18  Phase changed
DAY 22  Training event
DAY 31  AI detected unusual humidity behavior
DAY 44  Lighting output changed
DAY 75  Harvest
```

Manuelle und automatische Ereignisse werden kombiniert.

## 26. Bilder und Timelapse

Kameras einbindbar. Funktionen: regelmäßige Bilder, manuelle Aufnahme, tägliches
Referenzbild, Timelapse, Vergleich verschiedener Tage, Timeline-Integration.
Beispiel: Capture every 10 minutes, Daily reference 12:00.

## 27. Computer Vision (spätere Ausbaustufe)

Erkennung von: Pflanzenfläche, Wachstumsgeschwindigkeit, Farbveränderungen,
Blattstellung, sichtbare Anomalien, Canopy-Homogenität.

**Wichtig:** Computer Vision erzeugt zunächst nur **Beobachtungen**, keine Aktionen.
Beispiel: "Die sichtbare Canopy-Fläche ist innerhalb von sieben Tagen um 17 % gestiegen."

## 28. AI Architecture

AI ist **kein einzelnes Modell**.

```
              AI Coordinator
        ┌───────────┼───────────┐
   Analytics    Prediction   Assistant
        │            │            │
   Anomalies    Forecasts    Natural Language
```

## 29. AI Analytics Engine

Erkennung ungewöhnlicher Muster:
- RH steigt schneller als normal
- Temperatur reagiert trotz höherer Lüfterleistung nicht
- Sensor A weicht ungewöhnlich stark von Sensor B ab
- Energieverbrauch der Abluft seit drei Tagen erhöht

## 30. Forecast Engine

Kurzfristig: Temperature in 30 min, Humidity in 30 min, CO2-Trend, Expected
nighttime humidity, Expected device output.

Später: Expected water requirement, Expected environmental load, Expected energy
consumption.

Modelle: zunächst einfache statistische Verfahren; später Gradient Boosting,
Time-Series Transformer, LSTM, spezielle Forecast-Modelle.

## 31. AI Advisor

Verbindet Grow-Konfiguration, aktuelle Werte, historische Daten, Trends, Geräte,
vergangene Aktionen und Resultate.

Beispiel: "Deine Luftfeuchtigkeit steigt jeden Abend durchschnittlich 4,6
Prozentpunkte nach Lights-Off. Die Abluft reagiert erst nach Überschreiten des
Grenzwerts. Eine frühere Erhöhung der Lüfterleistung könnte den Peak vermeiden."

## 32. Natural-Language Assistant

Benutzerfragen, z. B.: "Warum läuft meine Abluft gerade auf 68 %?", "Was hat sich in
den letzten drei Tagen verändert?", "Gab es letzte Nacht Probleme?", "Wie stabil war
das Klima diese Woche?", "Welche Geräte verbrauchen am meisten Strom?", "Warum ist
der VPD heute höher?"

AI greift dabei auf **strukturierte Plattformdaten** zu.

## 33. AI Tool Architecture

Das LLM bekommt **keinen** direkten Zugriff auf Geräte und keinen Schreibpfad an
Hardware vorbei an Safety Policy und Actuation Gateway (§34).

Der Werkzeugkatalog ist ein vom Backend registrierter, erweiterbarer
**Fähigkeitskatalog** — keine feste Liste einer bestimmten Anzahl Funktionen. Jede
Fähigkeit ist einzeln typisiert:

- eindeutiger Name und maschinenlesbare Beschreibung,
- strikt validiertes Eingabeschema und strukturiertes Ausgabeschema,
- Berechtigungsstufe **lesen**, **vorschlagen** oder **ändern**,
- Angaben zu Datenherkunft und Aktualität,
- definierte Fehler- und Unvollständigkeitszustände,
- eigene, modellunabhängige Tests.

Das Sprachmodell darf ausschließlich Fähigkeiten aufrufen, die dieser Katalog
tatsächlich enthält — ein nicht registrierter Aufruf ist technisch unmöglich, kein
Prompt-Problem. Neue Gerätearten oder Produktfunktionen erweitern den Katalog, ohne
dass eine feste Liste erlaubter Nutzerfragen oder Intents gepflegt werden müsste
(siehe ADR-0034 — die konkrete Umsetzung, der Grow Coach, ist seit WP-501 entfernt;
diese Anforderung gilt für jede künftige AI-Fläche gleichermassen).

Fähigkeiten der Stufe **ändern** erzeugen nie direkt eine Geräteaktion. Sie laufen
über dieselben Domain-Services, Validierungen und Audit-Pfade wie die klassische
Oberfläche und passieren wie jede andere Änderung Safety Policy und Actuation
Gateway.

Nicht erlaubt bleibt weiterhin ein direkter Aktorbefehl aus dem Modell heraus, etwa
`set_fan(100)`.

## 34. Safety Policy Engine

Zwischen AI und Hardware liegt **immer** die Safety Engine.

```
AI -> Proposed Action -> Safety Policy -> Automation Engine -> Device
```

Beispiel: AI fordert Light 100 %, Safety Policy erlaubt max. 85 % -> Action blocked.

## 35. Safety Constraints

Maximum/Minimum temperature, Maximum humidity, Maximum device output,
Maximum pump runtime, Minimum time between switching, Maximum watering amount,
Maximum daily watering, Sensor stale timeout.

## 36. Fail-Safe Behavior

Bei Ausfall zentraler Komponenten müssen Geräte einen definierten sicheren Zustand
erreichen.

```
Raspberry Pi offline -> ESP32 watchdog activated -> Fallback:
Exhaust 50 %   Circulation 50 %   Light follows local timer   Irrigation disabled
```

Der Grow darf nicht von einer funktionierenden Cloud abhängig sein.

## 37. Edge Controller

ESP32-Nodes halten einfache Fallback-Regeln lokal:
`IF no heartbeat from server > 60 sec -> activate fallback profile`

## 38. Alerting

Kanäle: Push, E-Mail, Webhook, Telegram/Discord (optional), lokale Benachrichtigung.
Severity: INFO, WARNING, CRITICAL.

```
CRITICAL
Canopy temperature 31.4 °C   Limit 30 °C   Duration 8 minutes
```

## 39. Energy Monitoring

```
ENERGY TODAY
Light 1.42 kWh   Exhaust 0.31 kWh   Circulation 0.12 kWh   Other 0.08 kWh
Total 1.93 kWh

Grow Summary: Total energy 94.7 kWh   Electricity cost 31.25 EUR
```

## 40. Cost Tracking

Strom, Wasser, Verbrauchsmaterial, Hardware, sonstige Kosten -> vollständige
Grow-Auswertung.

## 41. Grow Report

Automatisch nach Abschluss:

```
GROW #001
Duration 104 days        Average temperature 24.7 °C
Energy 93.8 kWh          Average RH 57.2 %
Water 81.2 L             Climate stability 91 %
Automation interventions 284   AI interventions 37   Manual interventions 19
```

## 42. Vergleich mehrerer Grows

```
                GROW 1    GROW 2
Energy          94 kWh    83 kWh
Water           81 L      74 L
Climate Score   87 %      94 %
Manual Actions  42        17
```

Frage: Welche Änderung hat tatsächlich etwas gebracht?

## 43. Experiment Framework

Grows als Experiment markierbar:

```
Question: Does predictive ventilation reduce RH spikes?
Baseline: Grow #001
Experiment: Grow #002
Primary metric: RH peaks after lights-off
```

## 44. API

REST:
```
/api/v1/grows        /api/v1/events
/api/v1/sensors      /api/v1/automations
/api/v1/devices      /api/v1/recommendations
/api/v1/measurements /api/v1/ai
```
Zusätzlich **WebSocket** für Echtzeitdaten.

## 45. MQTT

```
grow/001/node/canopy/temperature
grow/001/node/canopy/humidity
grow/001/device/exhaust/state
grow/001/device/light/state
```
Commands: `grow/001/device/exhaust/set`

## 46. Software Stack

- **Backend:** Python + FastAPI (gut für AI, starke Sensor-/Data-Libraries, async, OpenAPI)
- **Frontend:** React / Next.js
- **Database:** PostgreSQL + TimescaleDB
- **Message Bus:** MQTT / Mosquitto
- **Cache:** Redis (optional)
- **Deployment:** Docker Compose. Kubernetes nur falls wirklich erforderlich.

## 47. Services

```
services/
  auth/               automation/          analytics/
  device-registry/    climate-control/     ai/
  sensor-service/     grow-management/     camera/
  telemetry/          alerts/              reporting/
```

Zu Beginn als **modularer Monolith**. Keine Microservices erzwingen.

## 48. Repository-Struktur

```
grow-platform/
├── backend/   (api, core, devices, sensors, automation, analytics, ai, tests)
├── frontend/
├── firmware/esp32/
├── drivers/
├── docker/
├── docs/
├── simulations/
└── examples/
```

> **Nachtrag:** Der Name des Wurzelverzeichnisses ist hier nicht normativ. Das Repository
> heisst seit WP-048 `AutoFlower`; ein frischer Klon legt entsprechend ein Verzeichnis
> `AutoFlower` an (Handbuch A.3). Bestehende Arbeitskopien können weiterhin
> `grow-platform` heissen — der Verzeichnisname hat keine Bedeutung für den Bau. Die
> **Unterverzeichnisse** oben gelten unverändert.

## 49. Simulation Mode

**Sehr wichtig für AI-gestützte Entwicklung.** Die komplette Plattform muss ohne
echte Hardware laufen können.

```
Simulated Grow
Temperature 25 -> 29 °C   Humidity 55 -> 68 %   Exhaust automatic
```

## 50. Digital Twin

Jeder Grow bekommt später einen einfachen digitalen Zwilling: Current environment,
Device state, Expected environmental response, Historic response.

Beispiel-Wissen: "Eine Erhöhung der Abluft von 40 auf 60 % reduziert RH in diesem
Grow durchschnittlich um 3,1 Prozentpunkte innerhalb von 12 Minuten."

## 51. Learning from Actions

Jede Aktion wird ausgewertet:

```
ACTION Exhaust 40 -> 55 %
BEFORE RH 63.1 %   AFTER 15 MIN RH 59.8 %
RESULT -3.3 %   Effectiveness High
```

Das System baut ein Modell des konkreten Grow-Setups auf.

## 52. Adaptive Control

Gelernt wird: Welchen Effekt hat +10 % exhaust auf temperature, humidity, VPD?
Damit bessere Entscheidungen als eine statische Regel.

## 53. Optimization Engine

Ziele: Climate stability, Energy efficiency, Noise reduction, Minimum device wear.
Benutzer wählt Prioritäten:

```
Optimization Profile
Climate Stability 50 %   Energy Consumption 30 %   Noise 10 %   Device Wear 10 %
```

## 54. AI Memory

Grow-spezifisches Gedächtnis, **strukturiert gespeichert** — nicht nur in
LLM-Konversationen:

```
Grow #001
Humidity spike occurs after lights-off.
Previous recommendation worked.
Sensor #3 reads approximately 1.2 °C higher.
Exhaust above 80 % produces little additional benefit.
```

## 55. Recommendation System

Empfehlungen besitzen:

```
Title            Expected Result   Relevant Data
Observation      Risk              Status
Reasoning        Confidence
```

Status-Werte: `new`, `accepted`, `rejected`, `executed`, `successful`, `unsuccessful`.

Dadurch kann später gemessen werden, wie gut AI-Empfehlungen tatsächlich waren.

## 56. Audit Log

Jede Änderung wird gespeichert.

```
WHO    User · Automation · AI · System
WHAT   Device · Configuration · Target · Automation
WHEN   Timestamp
WHY    Reason
```

**Nichts darf stillschweigend passieren.**

## 57. Benutzerrollen

Später: Owner, Admin, Operator, Viewer. Für Einzelbenutzer zunächst optional.

## 58. Security

Grundregeln: lokale Authentifizierung · TLS · sichere Secrets · **keine Passwörter im
Repository** · API Tokens · Rollenmodell · signierte Firmware-Updates (später) ·
Device Authentication · Audit Log.

## 59. Updates

Plattform: Docker Update. ESP32: OTA Firmware Update.

Der Benutzer sieht:
```
Node 01   Firmware 1.4.3   Update available: 1.5.0
```

## 60. Plugin-System

Das System muss erweiterbar sein. Plugin-Typen:

```
Sensor Driver          Notification Provider
Device Driver          Analytics Module
AI Provider            Integration
```

Dadurch kann eine Community später Erweiterungen schreiben.

## 61. AI Provider Abstraction

AI darf nicht von einem Anbieter abhängig sein.

```
AIProvider
   ├── OpenAI      ├── Local Ollama
   ├── Anthropic   └── Custom
   ├── Gemini
```

Interface: `analyze(context)`, `recommend(context)`, `explain(action)`, `summarize(grow)`

## 62. Local AI

Optional laufen kleinere Modelle lokal: einfache Zusammenfassungen,
Anomalieklassifikation, Forecasting. Große Sprachmodelle können optional
Cloud-basiert laufen.

## 63. Home Assistant Integration

MQTT Discovery oder native Integration, damit Nutzer Geräte und Sensoren zusätzlich
in Home Assistant sehen.

## 64. Export

**Alle Daten gehören dem Benutzer.** Export als CSV, JSON, Parquet, Images,
Grow Report PDF (später). Keine Vendor-Lock-in-Datenbank.

## 65. Backup

Automatische Backups: lokal, NAS, S3-kompatibler Speicher, optional Cloud.

## 66. MVP — Version 0.1

Version 0.1 muss bewusst kleiner sein. Enthalten:

```
Grow erstellen         Dashboard        Gerät 0–100 %
ESP32 registrieren     Charts           Zeitplan
Temperatur messen      MQTT             Threshold Automation
RH messen              Gerät ON/OFF     Alerts
CO2 optional                            Event Log
Sensorwerte speichern
```

**Noch keine AI-Steuerung.**

## 67. Version 0.2

VPD · Grow phases · Profiles · PID · Energy monitoring · Camera · Timelapse ·
Multi-zone · Advanced rules

## 68. Version 0.3 — AI Advisor

LLM Assistant · Daily Grow Summary · Anomaly detection · Recommendations ·
Explain automation · Historical analysis

## 69. Version 0.4 — Predictive Control

Forecasting · Humidity prediction · Temperature prediction ·
Action effectiveness tracking · Adaptive control

## 70. Version 1.0 — Autopilot

Guarded autonomous control · Dynamic target optimization · Action prediction ·
Automated recommendations · Learning from previous actions · Complete Grow Report ·
Grow comparison

## 71. Zielzustand

Am Ende soll der Benutzer nur noch sagen müssen: *"Ich möchte diesen Grow möglichst
stabil und energieeffizient betreiben. Klima-Stabilität hat Priorität vor
Stromverbrauch."*

```
Sensors -> Current State -> Forecast -> Decision Engine -> Safety Policy
        -> Action -> Measured Result -> Learning
```

Geschlossener Regelkreis:

```
     ┌─────────────────────────────┐
     ▼                             │
SENSORS → ANALYSIS → DECISION → ACTION
     ▲                             │
     └──────── ENVIRONMENT ────────┘
```

## 72. Was das Produkt am Ende ist

Nicht nur ein Grow-Controller — vier Produkte in einem:

| Produkt | Aufgabe |
|---------|---------|
| **Grow Monitor** | überwacht sämtliche relevanten Zustände |
| **Grow Analytics** | analysiert Daten über Tage, Wochen, komplette Grows |
| **Grow Advisor** | AI erklärt Probleme und gibt Verbesserungsvorschläge |
| **Grow Autopilot** | steuert Geräte innerhalb festgelegter Sicherheitsgrenzen selbstständig |

## 73. Zentrales Differenzierungsmerkmal

Klassischer Grow-Controller: `Sensor -> Threshold -> Device`

Diese Plattform:
```
Sensors -> Historical Context -> Current State -> Trend Analysis -> Prediction
        -> Optimization -> Safety Check -> Action -> Measurement -> Learning
```

Der entscheidende Unterschied: Das System soll nicht lediglich auf Zustände
reagieren. Es soll **verstehen, wie das konkrete Grow-System auf Veränderungen
reagiert**, zukünftige Zustände prognostizieren und seine Steuerung anhand der
Ergebnisse kontinuierlich verbessern.

## 74. Anforderungen an die Coding-AI

Die Entwicklungs-KI muss das Projekt **inkrementell** entwickeln. Sie darf nicht
versuchen, sofort die gesamte Plattform zu implementieren.

Für jedes Feature, in dieser Reihenfolge:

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

**Jedes Hardware-Feature muss zusätzlich einen Simulation Driver besitzen.**
Dadurch kann die komplette Plattform ohne physische Hardware entwickelt und
automatisch getestet werden.

> Umsetzung dieser Vorgabe: `CLAUDE.md`, Abschnitt "Feature-Prozess".

## 75. Definition of Done für Version 1.0

Version 1.0 gilt als fertig, wenn ein Benutzer:

- die Plattform auf einem Raspberry Pi installieren kann
- einen Grow erstellen kann
- ESP32-Nodes automatisch hinzufügen kann
- Sensoren konfigurieren kann
- Geräte konfigurieren kann
- aktuelle Messwerte sehen kann
- komplette historische Daten sehen kann
- Grow-Phasen definieren kann
- Zielwerte festlegen kann
- Regeln erstellen kann
- PID-Steuerungen verwenden kann
- Benachrichtigungen erhalten kann
- AI nach dem Zustand des Grows fragen kann
- AI-Empfehlungen erhalten kann
- Empfehlungen genehmigen oder ablehnen kann
- AI innerhalb definierter Grenzen automatische Aktionen erlauben kann
- jederzeit nachvollziehen kann, **warum** eine Aktion ausgeführt wurde
- den kompletten Grow als Datensatz exportieren kann
- mehrere Grows miteinander vergleichen kann
- und das gesamte System auch **ohne Internet** weiterläuft

## 76. Produktvision in einem Satz

> Eine hardwareunabhängige Grow-Plattform, die den gesamten Grow misst, versteht und
> auswertet und sich schrittweise von einem intelligenten Monitoring-System zu einem
> sicheren, lernenden Autopiloten entwickelt.

## 77. Nachtrag 2026-08-29 — Bildgestützte AI-Auswertung

> Ergänzung zur Original-Vision, nicht Teil davon. Die Abschnitte §1–§76 bleiben
> unverändert; dieser Abschnitt präzisiert §26, §27 und §55 anhand einer Erfahrung aus dem
> echten Betrieb. Entscheidung dazu: [ADR-0019](adr/0019-bildgestuetzte-ai-auswertung.md).

### 77.1 Der Anlass: Aktoren gehören oft schon jemand anderem

Die Spec geht durchgehend davon aus, dass die Plattform Licht, Abluft und Umluft selbst
schaltet — §66 bis §70 sind darauf aufgebaut, bis hin zum Autopiloten (§70).

Im ersten realen Setup trifft das nicht zu. Ein typisches Komplettset (AC Infinity AI+
Controller mit SANlight-LED und Cloudline-Abluft) steuert **alle drei Aktoren** bereits
selbst: die EC-Lüfter über ein herstellereigenes UIS-Kabelsystem, die LED über ein
mitgeliefertes Dimmerkabel am selben Controller, das Licht zusätzlich über eine beigelegte
Zeitschaltuhr. Es gibt an keinem dieser Wege einen zweiten Anschlusspunkt. Ein Eingriff
hiesse, das Originalkabelsystem aufzutrennen — mit dem Verlust der Herstellerregelung, der
Garantie und, bei EC-Motoren, vermutlich der Funktion.

**Das ist kein Sonderfall, sondern der Normalfall.** Wer ein Komplettset kauft, kauft die
Regelung mit. Was jeder dieser Nutzer nicht hat, ist Substratfeuchte, eine unabhängige
Zweitmessung, eine lokale Historie ohne Herstellercloud — und eine Auswertung der Bilder.

### 77.2 Folgerung für den Ausbau

Die Reihenfolge aus §66–§70 bleibt gültig, bekommt aber eine zweite Lesart:

**Wahrnehmung ist herstellerunabhängig, Schalten ist es nicht.** Messen, auswerten,
erklären und empfehlen funktioniert bei jedem Setup gleich. Schalten funktioniert nur dort,
wo der Nutzer den Aktor selbst in der Hand hat. Ein Ausbauschritt, der Wahrnehmung
verbessert, erreicht darum alle Nutzer; einer, der Steuerung verbessert, nur einen Teil.

Daraus folgt **keine** Streichung der Steuerungsziele. Es folgt eine Priorisierung: eine
Funktion, die ohne Aktorzugriff nutzbar ist, hat den grösseren Wirkungsbereich, und
Bildauswertung ist die grösste davon, die es noch nicht gibt.

### 77.3 Was die Bildauswertung leisten soll

Aufbauend auf §26 (Bilder, tägliches Referenzbild) und §27 (Beobachtungen, keine Aktionen):

- **Beschreibung des sichtbaren Zustands** zu einem Bild, in einem Satz, wie ihn §27 für
  die klassische Bildmessung vorsieht.
- **Verknüpfung mit den Messwerten desselben Zeitraums** — die Aussage „die Blätter hängen"
  ist zusammen mit Substratfeuchte und VPD etwas anderes als für sich allein.
- **Ableitung einer Empfehlung** nach §55, mit Status `new`, die ein Mensch annimmt oder
  ablehnt. Nie eine Aktion (§27, ADR-0004).
- **Reihenbildung über die Zeit**, damit „seit drei Tagen heller werdende Blattspitzen"
  überhaupt aussagbar wird — dafür ist das tägliche Referenzbild aus §26 gedacht.

### 77.4 Was ausdrücklich nicht dazugehört

- **Keine Mandantenfähigkeit.** Der Gedanke, die Plattform für mehrere Nutzer zu öffnen,
  wurde erwogen und für diesen Stand **zurückgestellt**. Sie bliebe ein Einschnitt in
  Datenmodell, Rollen und Ablage und hat mit Bildauswertung nichts zu tun.

  > **Überholt am 2026-09-06 durch ADR-0025.** Der Benutzer betreibt mehrere Kunden auf
  > einem zentralen Server. Der Einschnitt ins Datenmodell bleibt trotzdem aus: getrennt
  > wird durch **eine Instanz je Kunde**, nicht durch `tenant_id`. Der Absatz bleibt
  > stehen, weil seine Begründung den Preis benennt, der damit umgangen wird.
  > Zieltopologie: `docs/CLOUD.md`.
- **Keine Diagnose.** Das System benennt, was zu sehen ist, und was die Messwerte dazu
  sagen. Eine Krankheitsdiagnose aus einem Kamerabild ist eine Behauptung, die es nicht
  belegen kann — ein Lichtreflex ist kein Mehltau.
- **Kein Weg zur Hardware.** Unverändert §27 und ADR-0004.
