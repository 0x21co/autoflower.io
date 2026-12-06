# Scope of functionality and development status

A detailed description of what AutoFlower can do and where its limits are. The short
overview is in [`README.md`](../../README.md), the current working state in
[`STATUS.md`](../STATUS.md) (German).

## Control loop

**The control loop runs:**

```
measurement → metric → rule → safety policy → device → audit entry
```

### Monitoring: are the values right at the moment?

The system does **not** have to control the devices to be useful. Whoever bought a complete kit
bought the control with it: light and fan hang on the
manufacturer's controller, and no software changes that (Spec §77). What everyone has
is perception.

`/ueberwachung` answers one question: *are the measured values right at the moment?* Current
value, target range and the share of the last 24 hours in range appear large and together
in one card. Cards that need attention come first; the 24-hour share is not a footnote.
Measurement time, deviation and trend can be expanded in readable measurement details. Missing
sensors, stale measurements and missing target ranges stay visible and prevent
a blanket all-clear. The assessment describes measured conditions, not
complete plant health.

Alarms are delivered as a local notification, by webhook or **by email**.

### AI mode: the system holds the phase itself

You tell the system which growth phase the grow is in, and from then on it knows
which values apply and holds them. Two templates are included: nine phases from
germination to fermentation for photoperiod varieties, seven for autoflowering varieties.
The numbers are researched and documented in `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §9.

**The mode generates rules, not switching commands.** From the phase, target values and the
role of each device a rule set is created, and it runs over the path above; there is
no second path to the hardware. What the system does comes down to five readable lines:

```
ai:exhaust:temperatur        PID to the phase target, inverse
ai:exhaust:temperatur-nacht  hysteresis on the night band, only when light is off
ai:exhaust:feuchte           humidity above band → exhaust up, high priority
ai:circulation:grundlast     constant 40 %, low priority
ai:light:plan                follows the light schedule of the phase
```

It is guided by **VPD**: temperature is controlled to its phase target, and
the matching humidity band is calculated back from that, intersected with the band of the phase,
because 70 % in late flowering is a mold risk even if VPD works out mathematically.
If the two do not fit together, it does not guess but reports.

Below autonomy level 3 the mode runs **dry**: the rules are fully
there and switch nothing. You see what the system would do before you give it the devices.

**It does not control irrigation, CO₂ dosing, pH or EC.** They are monitored. The
reasoning is in `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §6.4, and the mode says so
when switched on instead of hiding the gap.

Done: backend skeleton, data model with TimescaleDB hypertables,
telemetry ingest with time-series API, driver abstraction with MQTT and
simulation drivers, device registry, derived metrics (VPD, trends,
Climate Stability Score), rule engine with enforced hysteresis, PID controller,
Safety Policy Engine, Actuation Gateway and audit log, plus the simulation mode
with a physical grow box model.

In addition alerting with two levels, an audit log with impact measurement and a UI
with dashboard, history chart, timeline, device switching, automation overview,
alerts and log.

An installation can be set up entirely through the UI
(http://localhost:3000/setup): grow with zones and phases, sensors, devices,
safety limits, autonomy level. The device fields are generated from the
`config_schema` of the respective driver; a new driver brings its own fields.

Continuous control is there: a PID controller according to Spec §20 with the target value from the current
phase. In the simulator it holds temperature with a mean deviation of 0.022 K against
0.394 K for a threshold rule, which can be reproduced with
`run_scenario.py temperature_pid --compare temperature_threshold`.

Light schedules belong to the phase and ramp the lamp up and down
(Spec §12). The times are the system's local time (`MOTHERPLANT_TIMEZONE`); timestamps
are UTC everywhere.

`WS /api/v1/ws` delivers notifications in real time. **No state** goes over the socket;
the UI fetches it via REST as before. The reasoning is in
[ADR-0007](adr/0007-realtime-notifications.md).

The UI is attached to the real-time layer: a notification triggers an immediate
reload, measured at 959 ms from the MQTT publish to the value on the
screen. The connection state is shown in every view: a view that
silently shows old values is worse than one that says so.

Nodes can identify themselves with a token (`POST /api/v1/nodes/{id}/token`). The
check always runs, whether it is mandatory is configurable; the reasoning is in
[ADR-0008](adr/0008-node-tokens.md). **MQTT is deliberately not protected:** the
broker allows anonymous connections, which is acceptable for a box on a home network and not
in a network with foreign devices. `GET /health` points this out.

Notes and **images** are attached to the timeline: a note is an event with
`type: note`, an image belongs to it and appears next to it (Spec §16, §25, §26). Only
manual entries can be changed; an automatic event is the proof of
what the system did.

Images are stored as **files in a volume**, not as blobs in the database:
4–9 GB per grow would otherwise turn `pg_dump` into a backup nobody makes any more
([ADR-0009](adr/0009-bildablage.md)). The database row remains the truth about
which images exist; `GET /api/v1/images/orphans` names discrepancies
instead of claiming there cannot be any. **A backup therefore comprises two things.**

Cameras capture on their own: `interval_minutes` for interval capture, `reference_hour`
for the daily reference image in local time (Spec §26). **A camera is a source and
not an actuator**: its own driver contract, no path through the Actuation Gateway, no rows
in the audit log. When the last capture happened is derived from the image table: a
restart therefore does not capture again immediately, and a missed reference image is
made up for. The simulation camera delivers images without hardware (§49), with a canopy area
that grows over the days.

The **timelapse** runs in the browser on `/bilder`: the server sends the sequence, the
UI plays it. By default only the reference images; from all captures
a timelapse mostly shows the light turning on and off. Plus a comparison of two days
in day numbers ("DAY 2 versus DAY 13") and a gallery, because interval captures would otherwise
appear nowhere. A **video file** is available if ffmpeg is installed; it is
not in the image because it would almost quadruple its size
([ADR-0010](adr/0010-timelapse.md)). Without ffmpeg the endpoint says so instead of delivering an
empty download.

**Energy** is on the dashboard, in the presentation from §39, and **every number says
where it comes from**: measured, estimated from rated power, or not recorded at all. The
third case is the most dangerous because a sum without it looks complete; the
affected devices are therefore named. Without a set electricity price there are
no costs instead of a guessed number.

**Costs** (§40) have their own page, with **two totals, no combined one**: what a
grow consumed, and what the equipment cost. A lamp for 200 EUR runs through
many grows; charging it to the grow in which it was bought would distort every comparison
between grows ([ADR-0011](adr/0011-kosten.md)). Electricity cannot be
entered; it is calculated.

The **grow report** (§41) is on the dashboard: duration, energy, water, costs,
average values, climate stability and interventions per actor. Stability is calculated **per phase
against its target ranges**; a single number against the targets of the current phase
would have laid a flowering target over seedling data. And what could not be calculated is stated
below it: "Water 0.0 L" would claim that no watering took place.

The **comparison** (§42) puts grows side by side, with every quantity metric absolute **and per
day**, because a shorter grow consumes less without being more economical. It marks
**no winner**: a difference does not imply a cause, and what limits the comparison is stated
below.

A grow can be an **experiment** (§43): question, baseline, primary metric. Only metrics
the platform can measure can be evaluated; free text remains allowed and is labeled as
not measurable. And the result never says more than the data supports: **one run per
condition is a hint, not proof**, and a difference below 5 % is not one.

**Plugins** (§60) register themselves instead of being enumerated in the core: bundled ones via
the package `drivers/`, third-party ones via entry points, so **without changes to the core**.
`GET /api/v1/plugins` shows what is loaded and **what could not be loaded**; a
complete example is in [`examples/plugins/`](../../examples/plugins/). Of the six
kinds from §60 there are two; what is missing is named with the reason by the same endpoint.

**Home Assistant** (§63) sees sensors and devices via MQTT Discovery. A switching command
from there takes the same path as a click in the own UI, via the safety
policy and the Actuation Gateway (ADR-0004), never directly. Default is off: no
unsolicited messages on the own broker.

**All data belongs to the user** (§64), and there is now a button for it: every table
of a grow as **CSV or NDJSON**, streamed, so 2.3 million measurements do not blow up
memory. The **manifest** says beforehand what is in it and **what is not** (images are stored as
files, electricity costs are calculated), and contains the grow report as a fixed snapshot.

**Backups** (§65) are made by the system itself, **periodically and on by default**, because a
backup that someone has to start is none on an unattended device. Without `pg_dump`,
because that costs 85 MB in the image and would come in a version that does not match the server
([ADR-0012](adr/0012-backup.md)): tables as NDJSON, images as files, **schema from
the migrations**.

`scripts/backup.sh` **restores the backup right away**, into a throwaway database, with a
row comparison. A backup that was never restored is a guess; on the first run it was exactly that.
And `GET /health` states the age of the last backup, because a silently failed schedule looks exactly like a running one.

A **remote target** exists in two forms: a NAS is a mount (`BACKUP_DIR`), S3 is a dedicated,
lean client with AWS signing via `httpx`; no `boto3`, which would cost 32 MB for three
needed HTTP methods ([ADR-0016](adr/0016-s3-backup-ziel.md)). Only **encrypted**
backups leave the house, without exception, and a monthly cost cap is mandatory
as soon as a bucket is configured; there is no default value that could surprise anyone with a bill.

A grow can be taken along as **one file**: a ZIP with manifest, all tables and
the images, built via a stream so that 9 GB of images need no memory. **Parquet**
is available if `pyarrow` is installed (197 MB in the image, therefore optional like ffmpeg); the
button only appears then, and otherwise the endpoint says why. The **grow report as PDF**
(§64), by contrast, is always there: reportlab costs only 8.7 MB and is therefore part of the base image,
not an optional post-install.

The system **notices** unusual things, all four patterns from §29: a measured quantity that changes
faster than usual in this grow; two sensors of the same quantity that
drift apart; a device that switches without anything changing; a consumption that has been
above the usual for three days. What is "normal" is the history of **this**
grow, calculated with median and MAD so that a single spike does not define what is normal.
Every observation carries its evidence so that someone can disagree.

And it **suggests** what to do (§55): "Ramp up exhaust 15 minutes before lights-off"
with the observation it follows from, the expected result, the risk and a
calculated confidence value. A human decides. From autonomy level 3 (§3)
there is a button for it:
approving switches via the **same** path as every manual action (safety check,
device actuation, log), and the log shows the human as the originator, because they
decided. What came out of it is measured by the system itself: the impact measurement evaluates the
intervention, and from that comes "helped" or "had no effect". That makes it traceable at the end of a
grow how good the suggestions really were.

From level 4 the system acts itself, but **only for devices for which a range has been
explicitly set**, and only within it. What would first have to be limited it does not do: limited,
it would switch something other than what the suggestion says. And a recommendation that nobody has looked at
is not caught up on; the deadline of the action applies. The log then shows `ai` as the
originator, and the recommendation states explicitly that nobody approved it.

Two decisions here are more important than the thresholds: whether an intervention worked is
**calculated by no one twice**: the detector counts what the impact measurement has already
evaluated in the audit log. And a phase start in the comparison period is **named**, not
calculated out: otherwise there would be two weeks of silence after every change, exactly when
the most changes. And **it does not act**: the path to action goes via recommendations
and the autonomy level.

It **predicts short-term** how temperature, humidity, CO2 and VPD will stand in 15, 30 and 60
minutes, and how well it knows that. The yardstick is "the value stays as it is":
what this forecast does not beat has contributed nothing, and the answer says in one number
whether it beats it. The method lives on **smoothing**, not on trend; extrapolating the measured
rise linearly is worse on every horizon because it is mostly
sensor noise. What grows with the horizon is therefore not the value but the
error margin: 0.26 °C at 15 minutes, 0.71 °C at one hour.

For the night it says something different, because something different applies there: the humidity jump after
lights-off is in no trend of the last twenty minutes. It calculates with the
history of the **same time of day**: "after lights-off humidity in this
grow rises by +8.0 percentage points (± 0.7, 6 nights)". And it shows what the rules would
probably do at the forecast situation, **without switching anything**, with the note on what
this preview is not: it does not project the chain of interventions forward; that is what the
simulation is for.

And it **learns how this particular grow reacts to devices** (§50–§52): from four or more
measured actions, a robust effect per device and quantity is built, including spread,
uncertainty, sample size and time range. `/digital-twin` shows the current state and this
structured memory. A new action is evaluated against the learned expectation; the PID
carefully blends it in as feed-forward. If the model and the configured
control direction contradict each other, the static PID stays unchanged. Switching still happens only via
the safety policy and the Actuation Gateway.

**A grow node must not depend on the cloud, and not on the hub either.** If the
Raspberry Pi fails, the ESP32 node activates a fallback profile itself after 60 seconds without a hub heartbeat (§36, §37):
exhaust and circulation at 50 %, light follows a local
schedule, irrigation is blocked. The state machine for this, plus the MQTT payload codec
from `docs/MQTT.md`, is deliberately separate from the WiFi/MQTT connection (ADR-0014) and therefore
natively testable without any target hardware: `firmware/esp32/core/`, 25 tests in the gate check. The
hardware connection (WiFi, MQTT-TLS, GPIO/PWM/0–10 V, hardware watchdog) is built and the
PlatformIO build for `esp32dev` measured (flash 60.8 %, RAM 13.8 %); operation on real
target hardware remains open until F-004 names it.

**Firmware updates are rolled out signed, not reloaded blindly** (§59, ADR-0018): a
release is signed with ECDSA (P-256) on registration (`scripts/firmware_key.sh` generates
the key pair), `POST /nodes/{id}/ota` triggers it via MQTT, and the node verifies the
signature before it loads even one byte of the file. A wrong or redirected source address
can at most deliver discarded bytes, never an accepted forgery. A failure during
the update (invalid signature, aborted download, wrong checksum) leaves the running
firmware untouched.

**Whoever does not operate the system alone** can switch on a login (§57): local
users with four roles, passwords with PBKDF2, sessions that can be revoked **immediately**.
It is **off** by default: a forced login on a device in your own network
ends with a password on a note at the tent. A wrong session token is rejected anyway,
always, and `/health` says whether the system runs protected: the most dangerous case is
not an open system but one that you believe to be closed.

**Version 0.1 (MVP per Spec §66) is complete, and so is 0.2 (§67)**: VPD, phases,
profiles, PID, energy, costs, camera, timelapse, multi-zone, extended rules, plugin system,
export and backup are in place. Version 0.3 (§68) is complete; of 0.4 (§69) the forecast,
grow-specific digital twin and adaptive control are built, including the forecast band in the history
and error margin on the dashboard, and §55 derives suggested actions from them (the weighted
multi-objective optimization from §53 was removed again completely after completion at the explicit
request of the user, WP-108);
all six autonomy levels (§3) are in place,
up to a system that acts on its own within explicitly permitted ranges. In addition the
local login (§57, §58) with roles, login form and user management, and a
retention rule for images that deletes nothing by default, and delivery channels for alarms that
register themselves as plugins, with a button that sends a test message, because a delivery path
that was never tried is a guess. The MQTT broker can be closed with credentials
and **operated over TLS**: a script generates a small CA of its own, and the
broker accepts the encrypted port *in addition*, not instead: a node that does not yet know the CA
would otherwise fall silent, and a system whose nodes are silent looks like a broken one.
**The same CA also carries the UI**: an opt-in nginx service
(`docker compose --profile tls up proxy`, [ADR-0017](adr/0017-tls-oberflaeche.md))
terminates TLS in front of it; Caddy's automatic internet HTTPS would have been unwanted default
behavior for a system without a public domain. **Backups can be
encrypted**, with a public key whose private part is stored elsewhere, or
with a passphrase; at every backup the system says which of the two applies, and what it can
check with it and what it cannot. A **remote target** (S3, [ADR-0016](adr/0016-s3-backup-ziel.md))
accepts only encrypted backups, with a mandatory cost cap per month.

The current state is **always** in [`STATUS.md`](../STATUS.md) (German).
