# AutoFlower: Functional Specification

> Source: original vision of the client, adopted with section numbers.
> This file is the **functional reference**. Work packages
> refer to the section numbers here. Do not read it completely; only the
> referenced sections.
>
> **Status: complete.** §1–§76 adopted completely (as of 2026-08-26), plus §77
> as an addendum from real operation (2026-08-29, [ADR-0019](adr/0019-bildgestuetzte-ai-auswertung.md)).
> §1–§76 remain unchanged by it.

## 1. Vision

A locally operable **Grow Operating System** that brings sensors, devices, automation,
data analysis and AI together in one interface. Difference from the classic
grow controller: it does not merely react to fixed thresholds.

The system shall:
- monitor the grow completely
- store all relevant data long-term
- detect correlations
- identify problems early
- make suggestions for improvement
- forecast future states
- on request automatically initiate countermeasures
- explain and log decisions completely

**Long-term goal:** The user defines conditions and goals. The platform
decides independently, within defined safety limits, how light, climate,
irrigation and other devices are controlled.

## 2. Product principles

**Local First**: core function without cloud and without internet. Internet/cloud are
optional extensions for: remote access, backups, push notifications,
larger AI models, multi-site management, community data, SaaS functions.
If the internet fails, the grow keeps running.

**Hardware-agnostic**: no manufacturer dependency. Supported via drivers:
ESP32, MQTT, ESPHome, Modbus, Zigbee, Z-Wave, Shelly, Tasmota, 0–10 V, PWM,
relays, smart plugs, manufacturer-specific APIs.

**Explainable Automation**: every automatic change is traceable:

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

**Progressive Autonomy**: AI does not get full control immediately.

## 3. Autonomy levels

| Level | Name | Behavior |
|-------|------|----------|
| 0 | Monitoring | measure and store only; no recommendations, no control |
| 1 | Insights | AI analyzes data, describes patterns |
| 2 | Recommendations | AI suggests changes; user: Accept / Ignore |
| 3 | Approval Automation | AI creates concrete actions; execution only after Approve/Reject |
| 4 | Guarded Autopilot | AI acts on its own within defined value ranges |
| 5 | Full Autopilot | system controls largely on its own; user sets target values, ranges, phase, priorities, safety limits |

Level 1 example: "Humidity regularly rises within the first 45
minutes after the light switches off." / "The exhaust runs on average 78 % of the
time above 70 % output."

Level 2 example: "Recommendation: raise exhaust by 10 % already 15 minutes before lights-off."

Level 3 example: Proposed action: Exhaust 45 % -> 55 %, Duration 30 minutes,
Reason: Predicted humidity spike. [Approve] [Reject]

Level 4 example: Exhaust allowed range 30–75 %, Humidifier 0–40 %, Light 60–100 %.

## 4. Overall system: five logical layers

```
User Interface        Dashboard / App / PWA / API
Intelligence Layer    AI / Prediction / Optimization / Recommendations / Anomaly Detection
Automation Engine     Rules / PID / Schedules / Safety
Hardware Abstraction  Drivers / Devices / Sensors
Physical Hardware     ESP32 / Sensors / Lights / Fans
```

## 5. Hardware architecture: Central Hub

Reference platform: Raspberry Pi 4 or 5. Tasks: backend, database,
automation engine, AI services, MQTT broker, web server, device registry, API,
data analysis.

## 6. Sensor nodes

Sensors not with long cables directly on the Pi, but:

```
Sensor -> ESP32 Node -> Wi-Fi/Ethernet -> MQTT -> Central Hub
```

Every ESP32 is a **Grow Node**. Example:
- Grow Node #1, Location Canopy: Temperature, Humidity, Light, CO2, Leaf Temperature
- Grow Node #2, Location Root Zone: Temperature, Substrate moisture, Water temperature, EC, pH

## 7. Supported sensor types

Sensors are treated as **generic measurement sources**.

Core: air temperature, relative humidity, CO2, light, substrate moisture,
leaf/surface temperature, water temperature, tank level, power consumption,
power draw.

Optional: air pressure, VOC, air velocity, weight, flow, pH, EC,
water consumption, leak sensor, door sensor, cameras.

The data model must **not** be fixed to these sensors. New
sensor types must be addable via plugins.

## 8. Actuators

Every controllable device is an **Actuator**: lamp, exhaust, circulation, humidifier,
dehumidifier, heater, air conditioner, irrigation pump, valve, CO2 system.

Control methods: ON/OFF, 0–100 %, PWM, 0–10 V, device-specific command.

## 9. Device driver architecture

Devices are **not** programmed directly in the automation logic.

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

Capabilities example:
```json
{ "power": true, "dimming": true, "minOutput": 0, "maxOutput": 100,
  "telemetry": true, "powerMeasurement": true }
```

## 10. Device registry

All devices are registered centrally.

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

The platform thus knows: device, position, capabilities, driver, limits, current state.

## 11. Grow concept

A **Grow** is an object of its own:

```
Grow
 ├── Plant        ├── Automation
 ├── Environment  ├── Measurements
 ├── Devices      └── AI Analysis
 ├── Sensors
 ├── Timeline
 ├── Events
```

Attributes: name, start date, number of plants, genetics/variety (optional), medium,
container size, growth phase, light schedule, target parameters, notes, images, costs,
energy consumption, irrigation events.

## 12. Grow phases

Freely configurable phases, e.g. Seedling, Vegetative, Transition, Flower,
Late Flower, Drying. Every phase can have its own target ranges.

```yaml
phase:
  name: flowering
  targets:
    temperature: { min: 22, target: 25, max: 28 }
    humidity:    { min: 45, target: 55, max: 62 }
```

**Important:** target values must not be hard-coded; they are stored as a
**Grow Profile**.

## 13. Grow profiles

Create, import, export profiles. Example: "Indoor Soil, 60×60, 200 W LED"
with environment, lighting, climate and irrigation profile. Later shareable between
users.

## 14. Telemetry

Every sensor value is stored with metadata:

```json
{ "timestamp": "2026-09-14T14:42:17Z", "grow_id": "grow-001",
  "sensor_id": "canopy-temp-01", "type": "temperature",
  "value": 25.4, "unit": "celsius", "quality": 0.98 }
```

Measurement interval configurable. Examples: Temperature 10 s, Humidity 10 s, CO2 30 s,
Power 5 s, Soil 60 s.

## 15. Time-series database

TimescaleDB or InfluxDB. **Recommendation: PostgreSQL + TimescaleDB**: one database
holds relational data, time series, JSON, events, users and
grow configuration at the same time.

## 16. Event system

Besides measurements there are **events**: Plant watered, Light changed,
Sensor disconnected, Door opened, Grow phase changed, AI recommendation created,
Automation triggered, Device failed, User added note, Photo captured.

```json
{ "type": "irrigation", "timestamp": "...", "grow_id": "...",
  "amount_ml": 2200, "source": "manual" }
```

## 17. Automation engine

Initially **independent of AI** and **deterministic**.

Simple: `IF humidity > 65 % THEN exhaust = 70 %`

Complex:
```
IF   humidity > 62 %
AND  lights = OFF
AND  humidity_trend > +1 % / 10 min
THEN exhaust += 10 %
```

## 18. Rule engine

Rules consist of: trigger, conditions, actions, constraints, cooldown, priority.

```yaml
automation:
  name: humidity-control
  trigger:    { sensor: humidity, above: 62 }
  conditions: { phase: flowering }
  action:     { device: exhaust-main, output: 70 }
  cooldown:   300
  priority:   high
```

## 19. Hysteresis

Frequent switching on and off must be prevented.

Right: Humidifier ON < 52 %, OFF > 57 %.
Wrong: ON < 55, OFF > 55.

## 20. PID control

For continuously controllable devices. Example: Target 25.0 °C, Current 26.2 °C,
Controller output Exhaust 47 %.

PID configuration: Kp, Ki, Kd, minimum, maximum, sample interval.
Automatic PID tuning can be added later.

## 21. Derived metrics

Calculated from raw data: VPD, leaf VPD, temperature gradient, humidity trend,
CO2 trend, energy consumption per day, water consumption, device runtime,
average fan output, stability, climate deviation.

```
Climate Stability Score
Temperature 93 %   Humidity 88 %   VPD 91 %   Overall 90.7 %
```

## 22. Zones

A grow can have several zones: Canopy, Root Zone, Intake, Exhaust, Room,
Water Tank. This makes the following comparable:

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

Time ranges: 1 h, 6 h, 24 h, 7 d, 30 d, Entire Grow.

Displayable on top of each other: temperature, RH, VPD, CO2, light, device outputs, energy,
irrigation, events. AI actions are drawn in as markers so that it becomes visible
whether an action worked.

## 25. Grow timeline

```
DAY 1   Grow started
DAY 4   First irrigation
DAY 18  Phase changed
DAY 22  Training event
DAY 31  AI detected unusual humidity behavior
DAY 44  Lighting output changed
DAY 75  Harvest
```

Manual and automatic events are combined.

## 26. Images and timelapse

Cameras can be integrated. Functions: regular images, manual capture, daily
reference image, timelapse, comparison of different days, timeline integration.
Example: Capture every 10 minutes, Daily reference 12:00.

## 27. Computer vision (later stage)

Detection of: plant area, growth rate, color changes,
leaf position, visible anomalies, canopy homogeneity.

**Important:** computer vision initially produces only **observations**, no actions.
Example: "The visible canopy area has increased by 17 % within seven days."

## 28. AI architecture

AI is **not a single model**.

```
              AI Coordinator
        ┌───────────┼───────────┐
   Analytics    Prediction   Assistant
        │            │            │
   Anomalies    Forecasts    Natural Language
```

## 29. AI analytics engine

Detection of unusual patterns:
- RH rises faster than normal
- Temperature does not react despite higher fan output
- Sensor A deviates unusually strongly from sensor B
- Energy consumption of the exhaust elevated for three days

## 30. Forecast engine

Short-term: Temperature in 30 min, Humidity in 30 min, CO2 trend, Expected
nighttime humidity, Expected device output.

Later: Expected water requirement, Expected environmental load, Expected energy
consumption.

Models: initially simple statistical methods; later gradient boosting,
time-series transformer, LSTM, specialized forecast models.

## 31. AI advisor

Connects grow configuration, current values, historical data, trends, devices,
past actions and results.

Example: "Your humidity rises every evening by an average of 4.6
percentage points after lights-off. The exhaust only reacts after the
threshold is exceeded. Raising fan output earlier could avoid the peak."

## 32. Natural-language assistant

User questions, e.g.: "Why is my exhaust running at 68 % right now?", "What has changed in
the last three days?", "Were there problems last night?", "How stable was
the climate this week?", "Which devices consume the most power?", "Why is
VPD higher today?"

AI accesses **structured platform data** for this.

## 33. AI tool architecture

The LLM gets **no** direct access to devices and no write path to
hardware that bypasses the safety policy and the actuation gateway (§34).

The tool catalog is an extensible **capability catalog** registered by the backend,
not a fixed list of a particular number of functions. Every
capability is individually typed:

- unique name and machine-readable description,
- strictly validated input schema and structured output schema,
- permission level **read**, **propose** or **change**,
- information on data origin and freshness,
- defined error and incompleteness states,
- own, model-independent tests.

The language model may only call capabilities that this catalog
actually contains; an unregistered call is technically impossible, not a
prompt problem. New device types or product functions extend the catalog without
having to maintain a fixed list of permitted user questions or intents
(see ADR-0034; the concrete implementation, the Grow Coach, has been removed since WP-501;
this requirement applies equally to any future AI surface).

Capabilities of level **change** never create a device action directly. They run
through the same domain services, validations and audit paths as the classic
UI and, like every other change, pass the safety policy and actuation
gateway.

A direct actuator command from the model, such as
`set_fan(100)`, remains not allowed.

## 34. Safety policy engine

The safety engine sits **always** between AI and hardware.

```
AI -> Proposed Action -> Safety Policy -> Automation Engine -> Device
```

Example: AI requests Light 100 %, safety policy allows max. 85 % -> action blocked.

## 35. Safety constraints

Maximum/minimum temperature, maximum humidity, maximum device output,
maximum pump runtime, minimum time between switching, maximum watering amount,
maximum daily watering, sensor stale timeout.

## 36. Fail-safe behavior

On failure of central components, devices must reach a defined safe
state.

```
Raspberry Pi offline -> ESP32 watchdog activated -> Fallback:
Exhaust 50 %   Circulation 50 %   Light follows local timer   Irrigation disabled
```

The grow must not depend on a working cloud.

## 37. Edge controller

ESP32 nodes keep simple fallback rules locally:
`IF no heartbeat from server > 60 sec -> activate fallback profile`

## 38. Alerting

Channels: push, email, webhook, Telegram/Discord (optional), local notification.
Severity: INFO, WARNING, CRITICAL.

```
CRITICAL
Canopy temperature 31.4 °C   Limit 30 °C   Duration 8 minutes
```

## 39. Energy monitoring

```
ENERGY TODAY
Light 1.42 kWh   Exhaust 0.31 kWh   Circulation 0.12 kWh   Other 0.08 kWh
Total 1.93 kWh

Grow Summary: Total energy 94.7 kWh   Electricity cost 31.25 EUR
```

## 40. Cost tracking

Electricity, water, consumables, hardware, other costs -> complete
grow evaluation.

## 41. Grow report

Automatically after completion:

```
GROW #001
Duration 104 days        Average temperature 24.7 °C
Energy 93.8 kWh          Average RH 57.2 %
Water 81.2 L             Climate stability 91 %
Automation interventions 284   AI interventions 37   Manual interventions 19
```

## 42. Comparison of several grows

```
                GROW 1    GROW 2
Energy          94 kWh    83 kWh
Water           81 L      74 L
Climate Score   87 %      94 %
Manual Actions  42        17
```

Question: Which change actually brought something?

## 43. Experiment framework

Grows can be marked as experiments:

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
In addition **WebSocket** for real-time data.

## 45. MQTT

```
grow/001/node/canopy/temperature
grow/001/node/canopy/humidity
grow/001/device/exhaust/state
grow/001/device/light/state
```
Commands: `grow/001/device/exhaust/set`

## 46. Software stack

- **Backend:** Python + FastAPI (good for AI, strong sensor/data libraries, async, OpenAPI)
- **Frontend:** React / Next.js
- **Database:** PostgreSQL + TimescaleDB
- **Message bus:** MQTT / Mosquitto
- **Cache:** Redis (optional)
- **Deployment:** Docker Compose. Kubernetes only if really required.

## 47. Services

```
services/
  auth/               automation/          analytics/
  device-registry/    climate-control/     ai/
  sensor-service/     grow-management/     camera/
  telemetry/          alerts/              reporting/
```

Initially as a **modular monolith**. Do not force microservices.

## 48. Repository structure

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

> **Addendum:** The name of the root directory is not normative here. The repository
> has been called `AutoFlower` since WP-048; a fresh clone accordingly creates a directory
> `AutoFlower` (manual A.3). Existing working copies can still be
> called `grow-platform`; the directory name has no significance for the build. The
> **subdirectories** above apply unchanged.

## 49. Simulation mode

**Very important for AI-assisted development.** The complete platform must be able to run
without real hardware.

```
Simulated Grow
Temperature 25 -> 29 °C   Humidity 55 -> 68 %   Exhaust automatic
```

## 50. Digital twin

Every grow later gets a simple digital twin: current environment,
device state, expected environmental response, historic response.

Example knowledge: "Raising the exhaust from 40 to 60 % reduces RH in this
grow by an average of 3.1 percentage points within 12 minutes."

## 51. Learning from actions

Every action is evaluated:

```
ACTION Exhaust 40 -> 55 %
BEFORE RH 63.1 %   AFTER 15 MIN RH 59.8 %
RESULT -3.3 %   Effectiveness High
```

The system builds a model of the concrete grow setup.

## 52. Adaptive control

What is learned: what effect does +10 % exhaust have on temperature, humidity, VPD?
This enables better decisions than a static rule.

## 53. Optimization engine

Goals: climate stability, energy efficiency, noise reduction, minimum device wear.
The user chooses priorities:

```
Optimization Profile
Climate Stability 50 %   Energy Consumption 30 %   Noise 10 %   Device Wear 10 %
```

## 54. AI memory

Grow-specific memory, **stored in structured form**, not only in
LLM conversations:

```
Grow #001
Humidity spike occurs after lights-off.
Previous recommendation worked.
Sensor #3 reads approximately 1.2 °C higher.
Exhaust above 80 % produces little additional benefit.
```

## 55. Recommendation system

Recommendations have:

```
Title            Expected Result   Relevant Data
Observation      Risk              Status
Reasoning        Confidence
```

Status values: `new`, `accepted`, `rejected`, `executed`, `successful`, `unsuccessful`.

This makes it possible later to measure how good AI recommendations actually were.

## 56. Audit log

Every change is stored.

```
WHO    User · Automation · AI · System
WHAT   Device · Configuration · Target · Automation
WHEN   Timestamp
WHY    Reason
```

**Nothing may happen silently.**

## 57. User roles

Later: Owner, Admin, Operator, Viewer. Optional at first for single users.

## 58. Security

Basic rules: local authentication · TLS · secure secrets · **no passwords in the
repository** · API tokens · role model · signed firmware updates (later) ·
device authentication · audit log.

## 59. Updates

Platform: Docker update. ESP32: OTA firmware update.

The user sees:
```
Node 01   Firmware 1.4.3   Update available: 1.5.0
```

## 60. Plugin system

The system must be extensible. Plugin types:

```
Sensor Driver          Notification Provider
Device Driver          Analytics Module
AI Provider            Integration
```

This lets a community write extensions later.

## 61. AI provider abstraction

AI must not depend on one provider.

```
AIProvider
   ├── OpenAI      ├── Local Ollama
   ├── Anthropic   └── Custom
   ├── Gemini
```

Interface: `analyze(context)`, `recommend(context)`, `explain(action)`, `summarize(grow)`

## 62. Local AI

Optionally smaller models run locally: simple summaries,
anomaly classification, forecasting. Large language models can optionally
run cloud-based.

## 63. Home Assistant integration

MQTT Discovery or native integration so that users can additionally see devices and sensors
in Home Assistant.

## 64. Export

**All data belongs to the user.** Export as CSV, JSON, Parquet, images,
grow report PDF (later). No vendor lock-in database.

## 65. Backup

Automatic backups: local, NAS, S3-compatible storage, optionally cloud.

## 66. MVP: Version 0.1

Version 0.1 must be deliberately smaller. Included:

```
Create grow            Dashboard        Device 0–100 %
Register ESP32         Charts           Schedule
Measure temperature    MQTT             Threshold automation
Measure RH             Device ON/OFF    Alerts
CO2 optional                            Event log
Store sensor values
```

**No AI control yet.**

## 67. Version 0.2

VPD · Grow phases · Profiles · PID · Energy monitoring · Camera · Timelapse ·
Multi-zone · Advanced rules

## 68. Version 0.3: AI advisor

LLM assistant · Daily grow summary · Anomaly detection · Recommendations ·
Explain automation · Historical analysis

## 69. Version 0.4: Predictive control

Forecasting · Humidity prediction · Temperature prediction ·
Action effectiveness tracking · Adaptive control

## 70. Version 1.0: Autopilot

Guarded autonomous control · Dynamic target optimization · Action prediction ·
Automated recommendations · Learning from previous actions · Complete grow report ·
Grow comparison

## 71. Target state

In the end the user should only have to say: *"I want to run this grow as
stable and energy-efficient as possible. Climate stability has priority over
power consumption."*

```
Sensors -> Current State -> Forecast -> Decision Engine -> Safety Policy
        -> Action -> Measured Result -> Learning
```

Closed control loop:

```
     ┌─────────────────────────────┐
     ▼                             │
SENSORS → ANALYSIS → DECISION → ACTION
     ▲                             │
     └──────── ENVIRONMENT ────────┘
```

## 72. What the product is in the end

Not just a grow controller: four products in one:

| Product | Task |
|---------|------|
| **Grow Monitor** | monitors all relevant states |
| **Grow Analytics** | analyzes data over days, weeks, complete grows |
| **Grow Advisor** | AI explains problems and gives suggestions for improvement |
| **Grow Autopilot** | controls devices on its own within defined safety limits |

## 73. Central differentiating feature

Classic grow controller: `Sensor -> Threshold -> Device`

This platform:
```
Sensors -> Historical Context -> Current State -> Trend Analysis -> Prediction
        -> Optimization -> Safety Check -> Action -> Measurement -> Learning
```

The decisive difference: the system should not merely react to states.
It should **understand how the concrete grow system reacts to changes**,
forecast future states and continuously improve its control based on the
results.

## 74. Requirements for the coding AI

The development AI must develop the project **incrementally**. It must not
try to implement the entire platform immediately.

For every feature, in this order:

1. Define requirements
2. Define data model
3. Specify API
4. Define tests
5. Implement backend
6. Implement frontend
7. Provide simulation
8. Write documentation
9. Test integration
10. **only then** start the next module

**Every hardware feature must additionally have a simulation driver.**
This allows the complete platform to be developed and automatically tested
without physical hardware.

> Implementation of this requirement: `CLAUDE.md`, section "Feature process".

## 75. Definition of Done for version 1.0

Version 1.0 counts as finished when a user can:

- install the platform on a Raspberry Pi
- create a grow
- add ESP32 nodes automatically
- configure sensors
- configure devices
- see current measurements
- see complete historical data
- define grow phases
- set target values
- create rules
- use PID controllers
- receive notifications
- ask the AI about the state of the grow
- receive AI recommendations
- approve or reject recommendations
- allow the AI to take automatic actions within defined limits
- trace at any time **why** an action was executed
- export the complete grow as a data set
- compare several grows with each other
- and the entire system also keeps running **without internet**

## 76. Product vision in one sentence

> A hardware-independent grow platform that measures, understands and
> evaluates the entire grow and develops step by step from an intelligent monitoring system into a
> safe, learning autopilot.

## 77. Addendum 2026-08-29: Image-based AI analysis

> Supplement to the original vision, not part of it. Sections §1–§76 remain
> unchanged; this section refines §26, §27 and §55 based on an experience from
> real operation. Decision on it: [ADR-0019](adr/0019-bildgestuetzte-ai-auswertung.md).

### 77.1 The occasion: actuators often already belong to someone else

The spec assumes throughout that the platform switches light, exhaust and circulation itself;
§66 to §70 are built on that, up to the autopilot (§70).

In the first real setup this does not apply. A typical complete kit (AC Infinity AI+
controller with SANlight LED and Cloudline exhaust) already controls **all three actuators**
itself: the EC fans via a manufacturer-specific UIS cable system, the LED via a
supplied dimmer cable on the same controller, the light additionally via an included
timer. There is no second connection point on any of these paths. An intervention
would mean cutting the original cable system, with the loss of the manufacturer's control, the
warranty and, with EC motors, probably the function.

**This is not a special case but the normal case.** Whoever buys a complete kit buys the
control with it. What each of these users does not have is substrate moisture, an independent
second measurement, a local history without a manufacturer cloud, and an analysis of the images.

### 77.2 Consequence for the build-out

The order from §66–§70 remains valid, but gets a second reading:

**Perception is manufacturer-independent, switching is not.** Measuring, analyzing,
explaining and recommending work the same with every setup. Switching only works where
the user has the actuator in their own hands. A build-out step that improves perception
therefore reaches all users; one that improves control reaches only a part.

This does **not** mean the control goals are dropped. It means a prioritization: a
function that is usable without actuator access has the larger reach, and
image analysis is the biggest of them that does not exist yet.

### 77.3 What the image analysis shall deliver

Building on §26 (images, daily reference image) and §27 (observations, no actions):

- **Description of the visible state** for an image, in one sentence, as §27 provides for
  classic image measurement.
- **Linking with the measurements of the same period**: the statement "the leaves are drooping"
  means something different together with substrate moisture and VPD than on its own.
- **Deriving a recommendation** per §55, with status `new`, which a human accepts or
  rejects. Never an action (§27, ADR-0004).
- **Building series over time**, so that "leaf tips getting lighter for three days"
  can be stated at all; that is what the daily reference image from §26 is meant for.

### 77.4 What expressly does not belong to it

- **No multi-tenancy.** The idea of opening the platform to several users
  was considered and **postponed** for this stage. It would remain an intervention in the
  data model, roles and storage and has nothing to do with image analysis.

  > **Superseded on 2026-09-06 by ADR-0025.** The user operates several customers on
  > one central server. The intervention in the data model is still avoided: separation
  > is done by **one instance per customer**, not by `tenant_id`. The paragraph
  > remains because its reasoning names the price that is thereby avoided.
  > Target topology: `docs/CLOUD.md`.
- **No diagnosis.** The system names what is visible and what the measurements
  say about it. A disease diagnosis from a camera image is a claim it cannot
  back up; a light reflection is not mildew.
- **No path to the hardware.** Unchanged §27 and ADR-0004.
