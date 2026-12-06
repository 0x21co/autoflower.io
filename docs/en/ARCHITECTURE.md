# Architecture

> **Plant intelligence (planning state 2026-09-08):** For this feature the
> [product concept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md) and the
> [hardware plan](KI_VISION_HARDWAREPLAN.md) apply: observing, without an actuator path, Pi as an optional
> vision node. The existing control architecture below does not justify any
> control function of plant intelligence. This is not a change to the runtime code.

## Layer model (binding)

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
│ Safety Policy Engine   (mandatory pass-through)│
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

**Hard rules**

1. A layer knows only the layer directly below it. No reaching through.
2. **There is exactly one code path that switches actuators:**
   `automation.gateway.ActuationGateway.apply()`, behind
   `automation.safety.SafetyPolicy`. Any other write access to a driver is
   a bug. Exactly one endpoint leads there from outside:
   `POST /api/v1/devices/{id}/actuate`.

   The sequence is fixed: request → safety policy → driver → record state →
   audit entry. The audit entry is created **with** the action, not after it: otherwise
   there would be switching operations without a log, exactly the ones where something went
   wrong.

   State (`device_state`/`device_output`) and audit entry are written in **one**
   database transaction (WP-507); cache and event follow only after the
   commit. Only the driver call before it remains non-atomic: a crash exactly there leaves
   switched hardware without an entry, which the next state poll corrects.

   The grow timeline reads actual output changes directly from this
   audit log and merges them chronologically with `GrowEvent`. It does not create a
   second copy of the event for that: the audit remains the single truth for device, output,
   time, actor and reason. Blocked/failed attempts as well as
   requests without an output change stay in the audit and do not count as a
   switching operation.
3. The Intelligence Layer must **never** address actuators directly, only
   `propose_device_change()` (Spec §33).
4. Device-specific code lives exclusively in `drivers/`.
5. Target values, limits, intervals, thresholds: configuration or DB, **never** in code.

The [guide to the automation levels](BENUTZERHANDBUCH.md#die-autonomiestufen-0-bis-5-im-detail)
(part of the user manual, section B.8a) describes the runtime paths for rules,
recommendations and AI mode, including the respective level barriers and the
deviations from the older target picture.
[Analysis and data life cycle](ANALYSE_UND_DATENLEBENSZYKLUS.md) additionally separates
data collection, analysis, recommendation and action and documents the retention
and deletion semantics of the data created by them.

## Operating modes

| Mode | Description |
|------|-------------|
| `SIMULATION` (default in dev) | no hardware, grow simulator delivers measurements and reacts to actuation |
| `LOCAL` | production operation on the hub, fully functional without internet |
| `LOCAL+CLOUD` | additionally remote access, backups, push, larger AI models |

If cloud or internet fails, the system degrades to `LOCAL`, never to "off".

> **`LOCAL+CLOUD` is not being built** (ADR-0025, 2026-09-06). It is a *mirror operation*:
> the hub remains the truth, the cloud gets a copy. That would be a reconciliation of two
> data sets including conflicts, ordering and partial failures, and the gain would be
> remote access for customers who already have everything. The mode remains here as a possibility;
> **there is no code path to it**, and `cloud_enabled` switches nothing today.
>
> Instead there are **two forms that exclude each other**:
>
> | | **Form A: local** | **Form B: remote** |
> |---|---|---|
> | Hub | at the customer | the central one on Hetzner |
> | Mode | `LOCAL` | `LOCAL`, `MOTHERPLANT_PUBLIC_INSTANCE=true` |
> | Switching path | yes, complete | **no** |
> | Camera | yes (USB) | **no**, until WP-189 |
>
> Form B has **no actuator path**: not grayed out, but not present. The reason
> is the rule two paragraphs above: there is exactly one code path to the hardware, and
> it sits with the drivers. Sending a switching decision over an internet line
> would mean separating the safety decision and the actuator by a link that can fail,
> and at exactly the moment when a pump is already running.
>
> Target topology: `docs/CLOUD.md`.

## Deployment

**Three variants of the same stack** (ADR-0025):

| | File(s) | Purpose |
|---|---|---|
| Development | `docker-compose.yml` | `next dev`, source mounts, all ports on `BIND_ADDRESS` |
| Hub (Form A) | `+ docker-compose.prod.yml` | built images, no source mounts |
| Customer instance (Form B) | `+ docker-compose.instance.yml` | own project name, no host ports except MQTT/TLS, own network per customer |

In addition `docker/proxy/` as a **separate** Compose project: an nginx that distributes by hostname to the
instances and is attached to every instance network. It survives every single
instance. It is not operated by hand but with `scripts/instance.sh`.

A modular monolith (`backend/`) plus frontend, together via Docker Compose:
PostgreSQL + TimescaleDB, Mosquitto, backend, frontend, optionally Redis.
Reference hardware: Raspberry Pi 4/5. No microservices, no Kubernetes,
unless strictly required.

## Module boundaries in the backend

| Package | Responsibility |
|---------|----------------|
| `core` | configuration, logging, DB session, event bus, time, seed, plugin core, backup |
| `api` | HTTP/WebSocket, schemas, no business logic |
| `grow` | grow, zones, phases, profiles, **phase templates** (ADR-0020), events, cost items |
| `sensors` | sensor types (data-driven), telemetry ingest, derived metrics |
| `devices` | device registry, driver registry, state cache, health, **roles** (`roles.py`); the regular health check also takes over the device state reported by the driver into cache and database |
| `automation` | rule engine, PID (`pid.py`), scheduler, safety, actuation gateway, action log, **rule synthesis** (`synthesis.py`), **AI mode** (`ai_mode.py`), **consistency check** (`consistency.py`, WP-298) and **automation wizard** (`wizard.py`, WP-299) |
| `media` | image storage, camera contract and registry, capture scheduler (ADR-0009) |
| `analytics` | aggregation, anomalies, stability score, energy, costs, report, comparison, experiment, export |
| `ai` | insights, forecast, digital twin, recommendations, acknowledgement |
| `auth` | users, roles, sessions (Spec §57, §58, ADR-0013) |
| `alerts` | alerting: safety limit, target range, events, delivery channels (Spec §38) |
| `observations` | hardware-independent plant observation (docs/KI_VISION_HARDWAREPLAN.md, WP-245) |
| `integrations` | integrations with external systems via event bus/actuation gateway (Spec §60, §63) |
| `tests` | unit and integration tests, simulator fixtures |

According to Spec §48, `drivers/` sits next to `backend/` but is imported as the package `drivers`.
In the container it is therefore mounted into the source root
(`docker/docker-compose.yml`) and copied there in the image.

### AI providers

With the Grow Coach (WP-501) the entire language model provider layer
(`ai.provider.AIProvider`, `ai/providers/`, Ollama/OpenAI/Anthropic/Gemini) was also removed;
no remaining feature calls a language model. A future AI surface builds its
provider connection anew when it is needed.

### Image analysis

`media/vision.py` is the only place where an image goes to a model (ADR-0019). Image capability
is a **separate** protocol (`ai.provider.VisionProvider`) next to
`AIProvider`, not another mandatory method in it: not every model can handle images, and
a contract that only part of the providers fulfill with an exception is none. Whoever wants to
analyze asks `AIProviderRegistry.vision()`, which returns `None` if no
provider is configured, if the adapter cannot do images, **or if a
cloud provider is configured without explicit release for images**. The last case
is the important one: the decision on cloud sending sits in the registry and not
in every caller, so that it cannot be forgotten in one place.

The result is an `ImageObservation`: a **separate table**, not an `Insight`. An
insight is a calculated result with verifiable numbers (§29); an image analysis
is the statement of a model. Both in one table would mean presenting both
the same way in the report (§41), and lending the accuracy of a measurement to a model statement.
Provider, model identifier and prompt version are on every row, otherwise a series over
several weeks cannot be interpreted. From here there is **no** path to the hardware; an action
arises only via `Recommendation` and the existing approval path (ADR-0004).

The tool layer (`ai/tools.py`) maps exactly Spec §33. Read tools access existing
repositories and models. Write tools only persist recommendations; even
`propose_device_change` ends as `Recommendation(status=new, proposed_action=...)`. Only the
already existing approval/autopilot path may turn it into an action via `ActuationGateway`.
The coordinator (`ai/coordinator.py`) collects analytics, forecasts and this
structured data; it has no hardware path of its own.

The digital twin (`ai/digital_twin.py`) learns exclusively from the existing
impact block of the audit log. One model row per grow/device/quantity is structured
memory: median effect, spread, uncertainty, samples, time window and method. The
impact measurement receives the learned expectation via a small injected contract; the
automation package does not import the AI layer.

Adaptive control is an optional `ActionAdapter` on the `AutomationScheduler`: it may enrich a
PID `ProposedAction` within its already calculated limits, but not
execute it. After that `SafetyPolicy -> ActuationGateway -> DeviceDriver` applies unchanged.
The application context plugs in the adapter; without a model the static PID remains identical.

The optimization engine (`ai/optimization.py`) chains this adapter with a second step
that likewise only proposes. A persisted, activated grow profile weights
stability, energy, an openly named relative noise proxy and travel/switching changes as a
wear proxy. Candidates lie only between the current output and the PID/twin output.
Energy that cannot be measured is removed from the respective sum and the available weights
are normalized. Selection, individual values and sources end up in `ProposedAction.inputs` and thus
in the audit. No further device or safety path is created.

### Firmware

`firmware/esp32/` mirrors the same separation as `drivers/` relative to `backend/`, only on
the node side (ADR-0014): `core/` is pure, hardware-independent C++ (fail-safe
state machine, local light schedule, MQTT payload codec per `docs/MQTT.md`) and natively
testable without an ESP32; `src/` wires `core/` to WiFi, MQTT (optional TLS), GPIO/PWM/0–10 V
and a hardware watchdog (`esp_task_wdt`) and can only be compiled, not tested natively.
`core/` must never import `src/`.

**The configuration of a node has also lived in `core/` since WP-166a** (`node_config.h`,
`config_protocol.h`) and at runtime in the device's NVS (`src/config_store.cpp`).
`include/secrets.h` and `include/node_config.h` are now only an optional preset for
the developer path: a binary without them fits every node, and that is the prerequisite
for the hub being able to flash generically (ADR-0024). The field table in
`core/node_config.cpp` is the one place where protocol keys, NVS keys and
access come together; `src/config_store.cpp` only translates between it and `Preferences`.
The pin checks (ADC1 for analog sensors, no input-only pins for actuators) live there
too, because otherwise they would only show up on the device, where they would look like defective hardware.

The native test runs in the gate check
(`scripts/check.sh`) via a separate, pinned image (`firmware/esp32/Dockerfile.native`).
The `esp32dev` hardware build is manual (`docs/DEVELOPMENT.md`), measured on 2026-09-05
(flash 76.9 % without header files, 77.0 % with preset, RAM 14.8 %), but not part of the
automatic gate, because the ESP32 toolchain download brings no additional proof without target hardware.
The jump from 60.8 % (WP-027b) is the price of the TLS connection that can be switched at runtime:
`WiFiClientSecure` has been instantiated unconditionally since WP-166a and is thus
linked in.

**The first commissioning of a node runs via the hub** (WP-166b2, ADR-0024):
`devices/provisioning.py` describes what a board driver must be able to do (find, write
the factory image, serial console), `devices/node_setup.py` speaks the line protocol of the firmware
from WP-166a, and `api/v1/provisioning.py` strings both into one flow. The driver exists
twice: `drivers/esp32_serial.py` for real boards, `drivers/esp32_simulation.py` as the
simulation driver (§49); without the second the process could only be tested with hardware on the desk.
**Towards the outside there is no device path**, but a USB identifier, the same decision
as with the cameras, for the same reason. A node counts as confirmed only when it reports to the hub
(`Node.commissioning`), not because the serial output claims it.

**A release has carried two images since WP-166b1** (`devices/models.py`): the OTA image for
a running node and the optional factory image from offset 0 for an empty board. They
are not interchangeable but look the same, so `api/v1/firmware.py` checks both
directions against the content. The factory image carries **no** signature: it goes over a cable from the
hub to the board, not over a network, and an empty ESP32 would have nothing to verify it with anyway.

Firmware updates run signed over MQTT (WP-039b, ADR-0018): `backend/core/firmware_signing.py`
signs a release on registration (ECDSA P-256), `POST /nodes/{id}/ota` triggers the rollout
via `grow/{grow}/node/{id}/ota` (`docs/MQTT.md`), and `firmware/esp32/src/ota.cpp` verifies the
signature against the public key **from the node configuration** (NVS, since WP-166a:
it differs per installation and therefore cannot be in the binary) before even a byte
of the file is requested; without a key the update is rejected and that is stated. The pure parsing logic of the OTA command (`ParseOtaCommand`,
`core/mqtt_codec.cpp`) is, like the rest of `core/`, hardware-independent and natively tested.

Spec §48 describes the rough directory structure, §47 the module list. `grow`
corresponds to the service `grow-management` named there and is therefore a separate
package, although §48 does not list it individually.

Data flow is one-directional: `api -> services -> repositories -> db`.
Cross-connections run via the internal event bus, not via direct imports.

## Canonical patterns

**For each of these questions there is exactly one answer in the project.** Whoever builds a second
builds one that gets forgotten at the next change. The code review of 2026-09-01
(`docs/REVIEW.md`) checked the list and cleaned up the places where there were two.

| Question | The one answer | Where |
|---|---|---|
| How does an error get outside? | `{code, message, details, correlation_id}` for **every** path, including `HTTPException` and input validation | `core/errors.py`, handler in `api/main.py`, [ADR-0021](adr/0021-ein-fehlerformat.md) |
| Who may do what? | One middleware, patterns on path segments, unknown is denied | `api/auth_guard.py`, [ADR-0022](adr/0022-berechtigungspruefung-an-pfadmustern.md) |
| How does a node authenticate? | `X-Node-Token`, checked in the endpoint | `api/node_auth.py`, [ADR-0008](adr/0008-node-tokens.md) |
| Where does time come from? | `core.clock.Clock`, injected | see below |
| Where does configuration come from? | `core.config.Settings`, injected, never a module global, never hard-coded | `core/config.py` |
| How is validation done? | Pydantic at the system boundary, `extra="forbid"` | `api/v1/*.py` |
| How is the database accessed? | SQLAlchemy 2.0 `select()`, `AsyncSession` per request | `core/database.py`, `api/deps.py` |
| How do modules talk to each other? | `core.events.EventBus`, never direct imports across layer boundaries | `core/events.py` |
| What is money? | `Numeric(12,2)` / `Decimal`. A calculated value becomes money in exactly one place: `analytics.costs.as_money` | `grow/models.py` |
| What is a measurement? | `float`. A quantity, a temperature, a kWh reading, never commercially rounded | ibid. |
| How is paging done? | `limit` + `offset`, descending by time | `api/v1/audit.py`, `api/v1/events.py` |
| What blocks the event loop? | Nothing compute-intensive. What computes goes via `asyncio.to_thread` | `core/secrets.py`, `core/encryption.py` |

Two points in it are **deliberately not yet at the target**, and both are listed as open items
in `docs/REVIEW.md`:

* `detail` still sits in error responses next to `message`: the transition for around 135
  endpoints, see ADR-0021.
* Pagination is offset-based. On a growing table that is the wrong
  choice; today no caller pages deep enough for it to matter, and building a cursor that
  nobody uses would be the other kind of mistake.

## Time

No module calls `datetime.now()` directly. Time comes from `core.clock.Clock`:
`SystemClock` in operation, `SimulationClock` in time lapse (§49), `FrozenClock` in
tests. Without this abstraction cooldowns (§18) and hysteresis (§19) cannot be
tested, and the simulation mode could not play through a grow day in seconds.

## Data storage

One database for everything (Spec §15): relational data, time series
(TimescaleDB hypertables), JSON, events. Measurements are compressed and given a
retention policy; continuous aggregates provide the chart time ranges.

**One exception, and it is justified: images.** They are stored as files in a
volume (`MOTHERPLANT_MEDIA_ROOT`), not as blobs; ADR-0009 weighs this. In short: 4–9 GB
per grow turn `pg_dump` into a backup that on a Raspberry-Pi-class box
nobody makes any more, and ffmpeg reads image sequences for a timelapse as files.

The **database row remains the truth about which images exist**; the volume
holds only the content. The price of this exception, that the two can drift apart, is
paid and not weighed away: fixed order when writing and deleting,
`GET /images/orphans` names discrepancies, and a backup therefore comprises **two** things.

**The volume can also be the shared USB stick** (`Settings.media_target`, WP-515):
the same storage medium that the backup already manages (`core.usb_storage`), in a
separate subfolder `kamera/` next to `motherplant-backups/`. One management (mount,
format, status) for both uses: backup → USB stick remains the only
UI for it. `media.storage.resolve_root`/`build_store` resolve the target fresh on every
access instead of fixing it once: if the stick is missing, a
capture fails with a reason (same attitude as `backup_target`, no silent fallback
to the internal disk). If the target changes, existing images do not move along, just
as older backup generations stay at their previous location.

## Explicit complete deletion (UX-021)

The complete deletion confirmed by the user is an exception to the default
retention of history: `grow/deletion.py` cleans up grow-specific tables and media,
while reusable hardware is retained. API, transaction boundaries and
Timescale/filesystem handling are described in [GROW-DELETION.md](GROW-DELETION.md).

### Camera access in the production container

The shared V4L2 core creates video nodes in the private directory `/run/motherplant-camera`
owned by UID 10001 (ADR-0033). `MOTHERPLANT_CAMERA_DEVICE_ROOT`
overrides only the device folder; the stable USB identifier remains unchanged.
The existing CAP_MKNOD and device cgroup allow dynamic detection without a
root server and without a host `/dev` mount.


### Resolution of the manual device strength (WP-348)

`DeviceCapabilities.output_step` optionally reports the discrete step size in
percentage points from zero. The AC Infinity driver derives it from its number of levels.
The device view uses this resolution for detent steps and level display,
and for up to 20 levels additionally directly clickable dots. The effective upper limit
is rounded down to a reachable level. Without this capability percentage
operation is retained. Switching requests remain percentage values in the existing gateway.
Vibration on a level change is an optional browser feature; the visible
feedback and keyboard operation also work without vibration support.
