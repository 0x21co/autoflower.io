# AutoFlower

> Deutsche Version: [`docs/README.de.md`](docs/README.de.md). Most documentation is
> available in English under [`docs/en/`](docs/en/); the German originals in
> [`docs/`](docs/) remain authoritative, see [Translation status](#translation-status).

**Grow Operating System**: a platform that can run locally and brings sensors, devices,
automation, data analysis and AI for indoor cultivation together in one interface.

> **Status: early project, under development.** AutoFlower is developed by one person
> and used in their own grow. There are no long-term maintenance branches
> and no warranty. The software switches real devices (light, ventilation, heating):
> protection against overheating, overcurrent and water damage belongs in the hardware, not in
> the control logic alone. See [`SECURITY.md`](SECURITY.md).

AutoFlower is not a grow controller with threshold values. It monitors the grow completely,
stores everything long-term, detects correlations, forecasts states, suggests
improvements and can, within defined safety limits, counteract on its own.
Every decision is explained and logged.

## Principles

- **Local First**: the core functionality runs without cloud and without internet.
- **Hardware-agnostic**: ESP32, MQTT, Shelly, smart plugs, 0–10 V, PWM, relays and
  manufacturer APIs, all through drivers.
- **Explainable Automation**: every automatic change states the reason, measured values, forecast and
  confidence.
- **Progressive Autonomy**: six autonomy levels from "monitoring only" to "Full Autopilot".
  The user decides how much control the AI gets.
- **Safety first**: the Safety Policy Engine always sits between the AI and the hardware.
- **Simulation Mode**: the complete platform runs without real hardware.

## Autonomy levels

| Level | Name | Behavior |
|-------|------|----------|
| 0 | Monitoring | measure and store only |
| 1 | Insights | AI describes detected patterns |
| 2 | Recommendations | AI suggests changes (Accept / Ignore) |
| 3 | Approval Automation | AI creates actions, executed after approval |
| 4 | Guarded Autopilot | AI acts on its own within permitted ranges |
| 5 | Full Autopilot | system controls itself; the user sets goals and limits |

The detailed guide is in the
[User manual](docs/en/BENUTZERHANDBUCH.md#die-autonomiestufen-0-bis-5-im-detail).

## What it can do

The control loop: `measurement → metric → rule → safety policy → device → audit entry`.

- **Monitoring:** are the values right at the moment? Target range, share of time in range, trend and alarms
  (local, webhook, email, Telegram).
- **AI mode:** pick a growth phase and the system generates readable rules from it, driven by
  VPD. Below level 3 it runs dry, without switching anything.
- **Control:** rule engine with enforced hysteresis, PID controller, light schedules with ramps.
- **Analysis:** forecast for 15/30/60 minutes, anomalies, suggestions with impact measurement,
  grow-specific digital twin.
- **Data:** timeline with notes and images, timelapse, energy, costs, grow report,
  comparison of grows and experiments, export (CSV, NDJSON, ZIP, PDF).
- **Operations:** backups with restore test and encryption (NAS, S3), TLS, local login with
  roles, Home Assistant integration, signed firmware updates, plugin system.
- **ESP32 nodes** with a fallback profile if the hub fails.

Everything else, including the limits, is in [`FEATURES.md`](docs/en/FEATURES.md).

## Stack

Python · FastAPI · PostgreSQL + TimescaleDB · MQTT/Mosquitto · Next.js · Docker Compose ·
ESP32 firmware. Reference hub: Raspberry Pi 4/5 or a small PC.

## Getting started (simulation mode, no hardware needed)

Docker with Compose is required.

```bash
git clone https://github.com/0x21co/autoflower.io.git
cd autoflower.io
docker compose -f docker/docker-compose.yml up -d
```

This starts TimescaleDB, MQTT broker, backend and UI. The backend creates the schema itself at
startup (ADR-0023). Afterwards load the master data **once**; the command is
idempotent:

```bash
docker compose -f docker/docker-compose.yml exec backend python -m core.seed
```

- UI: <http://localhost:3000> (setup at `/setup`)
- API documentation: <http://localhost:8000/docs>

Run a simulated grow day:

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off
```

For operation with real hardware: [`DEPLOY.md`](DEPLOY.md) and
[`BETRIEB.md`](docs/en/BETRIEB.md). The defaults are deliberately open (no login, anonymous MQTT)
because they are meant for a box on a home network. For anything else, `SECURITY.md`
is the entry point.

## Layout

```
backend/     modular monolith (api, core, devices, sensors, automation, analytics, ai, tests)
frontend/    Next.js PWA
firmware/    ESP32 grow nodes
drivers/     device drivers (exclusively here)
docker/      Compose stack
docs/        specification, architecture, operations, decisions (ADR)
simulations/ scenarios for simulation mode
examples/    example configurations and plugins
```

## Documentation

| File | Content |
|------|---------|
| [`BENUTZERHANDBUCH.md`](docs/en/BENUTZERHANDBUCH.md) | for operators: installation to operation, every UI page explained |
| [`BETRIEB.md`](docs/en/BETRIEB.md) | install, update, backups, restore |
| [`FEATURES.md`](docs/en/FEATURES.md) | scope of functionality and limits in detail |
| [`ARCHITECTURE.md`](docs/en/ARCHITECTURE.md) | architecture and module boundaries |
| [`SPEC.md`](docs/en/SPEC.md) | functional specification |
| [`adr/`](docs/en/adr/) | architecture decisions made |
| [`DEVELOPMENT.md`](docs/DEVELOPMENT.md) (German) | developing, testing, simulating |
| [`MQTT.md`](docs/en/MQTT.md) | topic schema and payloads between hub and nodes |
| [`STATUS.md`](docs/STATUS.md) (German) | current working state |
| [`CHANGELOG.md`](docs/CHANGELOG.md) (German) | changes |
| [`OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) (German) | open points |

File names are kept identical to the German originals so that both trees can be compared
file by file.

## Contributing

Contributions are welcome, see [`CONTRIBUTING.md`](docs/en/CONTRIBUTING.md). Please report security
vulnerabilities according to [`SECURITY.md`](SECURITY.md). The project can also be worked on with AI agents;
the rules for that are in [`CLAUDE.md`](CLAUDE.md).

## License

AutoFlower is licensed under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0).
Anyone who offers a modified version as a network service must make the source code of that version
available to its users. Licenses of the libraries used:
[`THIRD_PARTY.md`](docs/en/THIRD_PARTY.md).

## Translation status

This tree is a hand-made English translation of the core documentation. It mirrors the German
structure and file names. Not translated (internal logs and working documents, German only):
`CHANGELOG.md`, `STATUS.md`, `REVIEW.md`, `DEVELOPMENT.md`, `CLAUDE.md`/`AGENTS.md`, `OPEN_QUESTIONS.md`.
Links to those files point to the German originals. The German README is [`docs/README.de.md`](docs/README.de.md).

**Done:** everything in scope: `README`, `CONTRIBUTING`, `THIRD_PARTY`, `FEATURES`, `ARCHITECTURE`, `MQTT`, `CLOUD`,
`SPEC`, `BETRIEB`, `BENUTZERHANDBUCH`, `adr/*` (0001–0039), `ANALYSE_UND_DATENLEBENSZYKLUS`, `GROW-DELETION`, `PFLANZENINTELLIGENZ_PRODUKTKONZEPT`, `KI_VISION_HARDWAREPLAN`, `AGENTEN_KONZEPT`, `CAMERA_EDGE_NODE`, `VISION_EDGE_SENSOR_FUSION`, `GROW-COMPANION-QA`, `KLIMA_AUTOMATIK_EINFACH_ERKLAERT`, `SAATGUT_WISSENSBASIS`, `TELEGRAM-NACHRICHTEN`, `WP-245_CLOUD_NODE_SENSOR_PARITY`, `WP-246_VISION_EDGE_SENSOR_FUSION`, `SECURITY` and `DEPLOY` (the latter two are the German root files, translated into `docs/en/`), `product/*` (8 files; four were already English and are copied unchanged), `design/*` (the Markdown documents incl. `redesign-2026/`; the HTML mock-ups stay German-only prototypes).

**Still to translate:** nothing. Caveat: links and anchors were not checked automatically and the translations were not proofread.
