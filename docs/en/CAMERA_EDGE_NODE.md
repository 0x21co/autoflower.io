# Raspberry Pi Camera Edge Node

**Status:** Proposal / implementation briefing  
**Goal:** A small, robust edge runtime for Raspberry Pi that operates a local USB/UVC camera, periodically captures images and transfers them authenticated to the AutoFlower cloud.

---

## 1. Summary

Besides ESP32/M5Stack hardware, AutoFlower should support a second type of edge device: a **Raspberry Pi Camera Edge Node**.

The Pi is **not a complete AutoFlower server**, **not a local hub** and **not an artificial ESP32 emulation**. It is a standalone runtime component within the same monorepo.

Its task is deliberately small:

1. detect a USB/UVC camera,
2. capture a JPEG on a schedule,
3. buffer the image locally and safely,
4. transfer it to the AutoFlower cloud over HTTPS,
5. reliably catch up on failed uploads later,
6. optionally report its state as health/heartbeat.

The first concrete target use case is:

> A Raspberry Pi 4 + USB camera, e.g. Logitech BRIO, captures roughly one image per hour in the grow tent and transfers it to AutoFlower Cloud. The cloud then treats the image like any other camera capture: storage, timeline, timelapse, comparison and AI/vision analysis.

---

## 2. Motivation

An ESP32/M5Stack camera makes sense as a cheap, compact standard solution. For high-quality image analysis, however, there are good reasons for a more capable camera on a Linux edge device:

- higher and more reproducible image quality,
- better optics,
- better control of exposure, focus and white balance,
- use of high-quality UVC webcams,
- stable 24/7 Linux environment,
- local buffering during internet outages,
- future extensibility for further camera or edge functions.

AutoFlower already has a near-production V4L2 camera driver at:

```text
drivers/camera_v4l2.py
```

This code already contains important building blocks that are not to be reinvented:

- USB/UVC camera detection,
- stable camera identification instead of permanently trusting `/dev/video0`,
- capture via `v4l2-ctl`,
- MJPEG/JPEG capture,
- configurable resolution,
- warm-up frames,
- camera controls,
- focus/exposure/white-balance control,
- error handling.

The edge runtime should reuse these capabilities or refactor them into a shared hardware building block.

---

## 3. Delimitation of roles

In the long term AutoFlower should know three clearly separated hardware/runtime roles.

### 3.1 Sensor node

Typical hardware:

- ESP32,
- M5Stack Atom / AtomS3,
- Olimex ESP32,
- similar microcontrollers.

Task:

- capture sensor values,
- transmit telemetry,
- simple actuation where needed,
- very small resource needs.

Example:

```text
ESP32 + temperature/humidity sensor
        |
        +--> HTTPS / MQTT --> AutoFlower
```

### 3.2 Camera edge node

Typical hardware:

- Raspberry Pi 4 or newer,
- Raspberry Pi OS / Debian,
- USB/UVC camera, e.g. Logitech BRIO.

Task:

- operate the camera locally,
- capture images on a schedule,
- buffer images,
- upload images safely to the cloud,
- optionally deliver health/heartbeat.

Example:

```text
USB camera
    |
    v
Raspberry Pi
    |
    +--> HTTPS image ingest --> AutoFlower Cloud
```

### 3.3 Local hub

Typical hardware:

- Intel NUC,
- mini PC,
- possibly a powerful Raspberry Pi.

Task:

- complete AutoFlower stack,
- backend,
- database,
- frontend,
- automation,
- local device communication,
- optionally local AI.

A camera edge node is **not a local hub**.

---

## 4. Deployment model

The components stay in the same repository, but are standalone deployables.

Target picture:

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

The exact module split can be adjusted during implementation. What matters is the separation as a standalone runtime.

### Deployables

```text
ESP32 / M5Stack:
    motherplant-firmware.bin

Raspberry Pi:
    motherplant-camera-edge

NUC / server:
    complete AutoFlower Docker stack
```

---

## 5. Architecture

### 5.1 Overall flow

```text
                     GROW TENT
                        |
                 USB/UVC camera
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
                        | JPEG + metadata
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

### 5.2 Basic principle

The cloud should not have to distinguish whether an image originally came from:

- ESP32-CAM,
- M5Stack CamS3,
- Raspberry Pi + Logitech BRIO,
- or a future camera source.

The shared logical model is:

> An authenticated node delivers an image of a known camera with capture time and metadata.

---

## 6. Existing AutoFlower components to be used

### 6.1 V4L2 camera driver

Existing:

```text
drivers/camera_v4l2.py
```

This driver is the technical basis for USB/UVC cameras under Linux.

Goal:

- do not build a second independent implementation for edge,
- extract a shared capture core if the current backend dependencies prevent a direct import,
- use the same camera detection and the same capture rules locally and on the edge node.

Possible refactoring:

```text
camera hardware core
        |
        +--> backend V4L2 camera plugin
        |
        +--> Raspberry Pi edge capture
```

### 6.2 Media pipeline

Existing under:

```text
backend/media/
```

Relevant modules:

```text
backend/media/camera.py
backend/media/capture.py
backend/media/models.py
backend/media/storage.py
backend/media/scheduler.py
backend/media/vision.py
backend/media/timelapse.py
```

The goal is to bring uploaded edge images into the same existing image/media world as quickly as possible.

There must be no separate "edge image" data world.

### 6.3 Camera API

Existing:

```text
backend/api/v1/cameras.py
```

Currently the server can, for example, trigger a camera itself via the configured driver.

The edge use case is different:

- the camera is not attached to the cloud server,
- the Pi captures locally,
- the Pi sends the finished image to the cloud.

An additional ingest path is needed for this.

### 6.4 Node authentication

Existing:

```text
backend/api/node_auth.py
```

Existing headers:

```text
X-Node-Id
X-Node-Token
```

The Raspberry Pi camera edge node should use this authentication too.

There should be **no separate Raspberry Pi authentication**.

---

## 7. Edge runtime

Working title:

```text
motherplant-camera-edge
```

Alternatively internally:

```text
motherplant-edge
```

The MVP, however, should contain only the camera edge function.

### 7.1 Responsibility

The runtime is responsible for:

- local configuration,
- camera detection,
- camera capture,
- scheduling,
- persistent offline queue,
- upload,
- retry,
- logging,
- health state.

### 7.2 Not responsible

In the MVP the runtime is explicitly **not** responsible for:

- complete AutoFlower backend,
- local PostgreSQL database,
- frontend,
- grow logic,
- automation engine,
- AI analysis,
- MQTT broker,
- general sensors,
- GPIO actuation,
- ESP32 emulation.

---

## 8. Camera detection

The camera must not be identified solely via a persistently stored path such as

```text
/dev/video0
```

Linux may number video nodes differently after a reboot or replugging.

The existing V4L2 driver already uses a more stable identification based on the camera's properties. This behaviour should be adopted.

Configuration example:

```yaml
camera:
  id: cam-canopy
  device_key: "046d:085e:SERIAL:0"
  width: 3840
  height: 2160
  warmup_frames: 15
```

A direct `/dev/videoX` path may optionally remain as a debug/fallback option.

---

## 9. Capture behaviour

### 9.1 Default

The edge node captures after a configured interval, initially e.g.:

```text
interval_minutes = 60
```

A single capture produces a JPEG plus metadata.

### 9.2 Image format

MVP:

```text
JPEG
```

No video, no live streaming.

### 9.3 Resolution

Configurable.

Example for Logitech BRIO:

```text
3840 x 2160
```

The modes actually supported must be checked via V4L2.

### 9.4 Reproducibility

For AI/comparison captures, constant camera settings are particularly important.

Where supported by the camera, these should be storable and applicable before capture:

- exposure,
- auto exposure on/off,
- focus,
- auto focus on/off,
- white balance,
- auto white balance on/off,
- further supported UVC controls.

The existing V4L2 driver already contains essential logic for this.

### 9.5 Warm-up

A camera may need several frames after opening before exposure/focus are stable.

The existing `warmup_frames` behaviour should be preserved.

---

## 10. Scheduling

MVP configuration:

```yaml
capture:
  interval_minutes: 60
```

Optionally later:

```yaml
capture:
  reference_hour: 12
  night_skip_enabled: true
  night_start: "22:00"
  night_end: "06:00"
```

Important:

The edge runtime must be able to control its own capture time. The cloud cannot trigger a camera that is physically attached to the Raspberry Pi through its local V4L2 driver.

Later the cloud can distribute configuration changes to the edge node. That is not necessarily part of the first MVP.

---

## 11. Persistent offline queue / spool

The offline queue is a mandatory part of the MVP.

A temporary network outage must not lose a capture.

Example:

```text
14:00 image captured -> upload failed -> keep locally
15:00 image captured -> upload failed -> keep locally
16:00 image captured -> upload failed -> keep locally
16:23 internet available again
      -> upload 14:00
      -> upload 15:00
      -> upload 16:00
      -> remove successful local files
```

### 11.1 File system proposal

```text
/var/lib/motherplant-camera-edge/
├── spool/
│   ├── <capture-id>.jpg
│   └── <capture-id>.json
└── state/
```

Alternatively a single small SQLite file can be used as a queue metadata database. For the MVP a robust file-based queue is also enough.

### 11.2 Requirements

- The queue survives a process restart.
- The queue survives a Raspberry Pi reboot.
- The JPEG is only deleted once the cloud has confirmed the upload.
- Upload order prefers the oldest capture first.
- The queue needs a configurable storage limit.
- When storage is full, the process must not uncontrollably fill the root file system.

### 11.3 Backpressure

Proposal:

```text
max_spool_bytes
max_spool_age_days
```

When exceeded:

- make the error state visible,
- apply a defined retention,
- never silently and uncontrollably fill storage.

Which captures may be deleted first must be specified deliberately. Default recommendation: discard the oldest not-yet-uploaded capture only as a last resort and report the state clearly.

---

## 12. Capture ID and idempotency

Every local capture receives a stable unique ID **before the first upload attempt**.

Example:

```text
capture_id = UUID
```

This ID stays the same across all retries.

Why:

The typical failure case is:

1. The cloud stores the image,
2. the reply to the Pi is lost,
3. the Pi believes the upload failed,
4. the Pi sends again.

Without idempotency the same image would be stored twice.

The cloud ingest must therefore recognize the same `capture_id` on a repeated upload and answer idempotently.

---

## 13. Timestamps

The relevant capture time is:

```text
captured_at
```

It is set on the Raspberry Pi at capture.

It must **not** be regenerated at the later successful upload.

Example:

```text
captured_at = 2026-09-07T14:00:03+02:00
uploaded_at = 2026-09-07T16:23:41+02:00
```

For timeline, timelapse and vision, `captured_at` is authoritative.

The Raspberry Pi therefore needs a reliable clock, by default via NTP/systemd-timesyncd.

---

## 14. Cloud image ingest

A dedicated authenticated ingest path is needed.

Possible API draft:

```text
POST /api/v1/cameras/{camera_id}/images
```

or, clearer as node ingest:

```text
POST /api/v1/ingest/cameras/{camera_id}/images
```

The concrete URL should fit into the existing API structure. The decisive point is the semantics: **the client delivers an already captured image.**

### 14.1 Request

Proposal: `multipart/form-data`

Fields:

```text
image          JPEG file
capture_id     stable unique capture ID
captured_at    ISO 8601 with time zone
width          pixels
height         pixels
```

Authentication:

```text
X-Node-Id: edge-growzelt-01
X-Node-Token: <secret>
```

Optionally later:

```text
sha256
firmware/runtime version
camera metadata
exposure metadata
```

### 14.2 Validation

The cloud must check at least:

- node token valid,
- node exists,
- camera exists,
- camera is assigned to this node or may be supplied by it,
- content type is allowed,
- file is actually a supported image,
- file size within limit,
- `captured_at` is plausible,
- `capture_id` is syntactically valid,
- `capture_id` is idempotent.

### 14.3 Storage

After successful validation, the existing image/storage path should be used.

The result must be a regular AutoFlower `Image` record.

No separate edge image model.

After that, existing functions should work without special treatment:

- image list,
- grow timeline,
- reference images,
- timelapse,
- vision/AI evaluation,
- retention.

---

## 15. Node authentication

The camera edge node uses the existing node token mechanism.

Headers:

```text
X-Node-Id
X-Node-Token
```

Backend basis:

```text
backend/api/node_auth.py
```

### Security rules

- HTTPS only,
- never put the token in the log,
- store the token locally with restrictive file permissions,
- own token per edge node,
- token must be revocable/rotatable server-side,
- a node must not automatically upload images for arbitrary foreign cameras/tenants.

---

## 16. Multi-tenant security

For the cloud version, tenant isolation is mandatory.

An authenticated edge node may access only resources of its own tenant.

The server must never take the tenant/grow assignment blindly from IDs sent by the client.

Check chain, roughly:

```text
token
  -> node
  -> tenant
  -> permitted camera
  -> grow / zone
```

A node of tenant A must never write an image into tenant B, even with a guessed `camera_id`.

---

## 17. Configuration on the Raspberry Pi

MVP proposal:

```text
/etc/motherplant-camera-edge/config.yaml
```

Example:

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

Secrets do not belong directly in a generally readable YAML file.

---

## 18. Provisioning

For the MVP, provisioning can deliberately be simple at first.

### Phase 1

The admin creates in AutoFlower:

1. node,
2. node token,
3. camera,
4. assignment camera -> node.

Afterwards the following is configured on the Pi:

```text
Cloud URL
Node ID
Node token
Camera ID
```

**Implemented in WP-218 — as one step, not four.** The four points above are
technically right and wrong as a work instruction: they describe three API calls, and
**every intermediate state is silent**. A node without a camera yields 404 at the ingest, a camera
without `node_id` yields 403 with a message that deliberately does not reveal what is missing (§16),
and without a token the Pi does not even get past the login. Anyone who stops halfway
sees nothing missing in the interface.

Hence:

* **Interface:** `/knoten`, tab "Kamera-Knoten (Raspberry Pi)". Three inputs, one click.
  Afterwards the access key and the ready-made YAML snippet are there to copy.
* **API:** `POST /api/v1/edge-cameras` creates node, camera, assignment and token in **one**
  transaction — all or nothing.
* **An existing token is not silently replaced** (409). A new one makes
  the running Pi silent immediately; that must not be a side effect of a second click.
* **The camera gets no schedule at setup** (`driver_type="edge"`,
  `interval_minutes` empty) — the YAML interval supplied counts as the starting value.
  **Since WP-547 (reversal of WP-218, at the user's request) the interface may
  set an interval afterwards:** the node fetches it via `GET /api/v1/ingest/cameras/{id}/
  config` (the same place as the image `controls`, ADR-0029) and adopts it without
  re-setup. `None` on the camera still means "the installation has said nothing about it" — then the
  local `config.yaml` applies.

The "Later" below remains open and is not obscured by this: a pairing code would have to use
the same transaction, just with a different trigger.

### Later

Possible more comfortable pairing:

- one-time pairing code,
- QR code,
- edge node registers against a short-lived enrollment token,
- cloud delivers node ID and long-term credentials.

This is **not an MVP requirement**.

---

## 18a. PTZ relay for a pan/tilt edge camera (WP-548)

**Not every edge camera is a silent V4L2 source.** An OBSBOT Tail Air (via
USB/UVC on this Pi, like any other edge camera) can additionally be panned,
tilted and zoomed — via VISCA over IP, a control channel of its own, independent of the
image itself. `motherplant_edge/ptz.py` passes such commands on.

**`remote_camera_id`, not necessarily `camera.id`.** PTZ applies to the camera row that
`remote_camera_id` names — usually the same as `camera.id` of this service instance (the
camera this Pi also captures), but as a field of its own, not as an assumption: a
mix-up with `camera.id` would be a silent, never-triggered command (first
built that way, found at the first hardware test and corrected — reasoning in the module header
of `motherplant_edge/config.py::Config.remote_camera_id`).

**The same remote-config channel as for the capture interval (ADR-0029):** `ptz_command`/
`ptz_command_requested_at` arrive additively via
`GET /api/v1/ingest/cameras/{remote_camera_id}/config`, just like `interval_minutes`
since WP-547. No wake-up mechanism of its own: if the installation wants PTZ, the node polls
every `fernkonfig.ABRUF_S_DRINGEND` (2 s) instead of every `ABRUF_S` (60 s) as long as
`stream_requested_until` of the remote camera is in the future — **the same field
the normal live view (ADR-0030) already sets**, not a new one.

**The VISCA byte sequences have not yet been verified on real hardware.** Research on the
Tail Air found two circulating UDP encapsulation variants
and no binding specification; `ptz.py` follows the common Sony VISCA set
and a common encapsulation, with exactly this caveat in the module header. Before the
first use: verify on the real camera, ideally with a packet capture
of the OBSBOT app.

**Two cameras on one Pi: two service instances.** The install script
(`scripts/install.sh`) so far sets up only a single, fixed-name instance
(service `motherplant-camera-edge`). If a Pi holds several cameras for different
grows (e.g. a normal camera via `camera_edge`/USB and additionally a PTZ-capable one
like the Tail Air), the second camera needs its own, manually set-up
instance — own directory `/etc/motherplant-camera-edge-<name>/`, own
systemd unit (copy of `systemd/motherplant-camera-edge.service` with adapted
`ExecStart`/`StateDirectory`/`ReadWritePaths`), but the **same node/token** as the
first instance, since it is physically the same Pi. Generic multi-instance support
in the installer is not built (as of 1 Nov.) — for the individual case manual
setup is enough.

### Addendum: SRT live video discarded, back to USB/UVC

**A first attempt sent the Tail Air's video via SRT directly to Hetzner**, bypassing the
Pi and the backend (real video instead of rolling single images). This
proved not stable enough on a real home connection: despite repeated latency tuning
(SRT buffer raised to 4000 ms), recurring packet loss with
multi-second delay spikes persisted on the Pi→Hetzner link, and the stream
broke off. At the user's request discarded in favour of the more reliable, simpler
solution: the camera now delivers via USB/UVC like any other edge camera — no
real video any more, but no dependence on upload bandwidth. Details and
the complete decision history: [`adr/0036-srt-statt-rtsp-fuer-ptz-kameras.md`](adr/0036-srt-statt-rtsp-fuer-ptz-kameras.md).
The PTZ capability was unaffected by this rebuild and remains.

---

## 19. Operation under Raspberry Pi OS / Debian

Target platform initially:

```text
Raspberry Pi OS Lite 64-bit
```

or compatible Debian ARM64.

### System packages

At least:

```text
v4l-utils
ca-certificates
python3
```

Further packages only where actually needed.

### systemd

Service:

```text
motherplant-camera-edge.service
```

Properties:

- starts at boot,
- restarts on process crash,
- runs as its own unprivileged user,
- membership in group `video`, if required,
- write access only to its own state/spool path,
- no root operation in the normal case.

Example service hardening:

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

The concrete unit must be tested against the device/sysfs accesses actually needed.

---

## 20. Network model

The Raspberry Pi needs **no incoming port from the internet**.

All communication is initiated by the edge node towards the cloud.

```text
Raspberry Pi --HTTPS--> AutoFlower Cloud
```

No:

- port forwarding,
- public SSH,
- incoming cloud->Pi requirement,
- VPN requirement.

SSH remains exclusively a local administration option and is not part of the AutoFlower protocol.

---

## 21. Retry strategy

Uploads must be repeated with backoff.

Proposal:

```text
30 s
60 s
120 s
240 s
...
max. 30 min
```

With a little jitter, so that many nodes do not resend at exactly the same time after a cloud outage.

Do not retry for clearly permanent errors such as:

```text
401 invalid token
403 forbidden camera
413 image too large
```

These cases must go into a visible error state.

For temporary errors such as:

```text
Timeout
DNS failure
Connection refused
502
503
504
```

the capture stays in the spool and is retried later.

---

## 22. Health / heartbeat

For pure image transport a heartbeat is not strictly required, but very useful.

A minimal heartbeat could report:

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

Interval e.g. 5 minutes.

Possible endpoint:

```text
POST /api/v1/nodes/{node_id}/heartbeat
```

or extend the existing node ingest structure.

From this the cloud can display (UI texts in German):

```text
Online
Letztes Bild vor 43 Minuten
3 Uploads warten
Kamera nicht gefunden
```

A heartbeat is recommended, but may if necessary follow after the pure image MVP.

---

## 23. Logging

Local logging via stdout/stderr and the systemd journal.

Examples:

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

Never log:

- node token,
- authorization secrets,
- complete sensitive credentials.

Optionally later structured JSON logs.

---

## 24. Security

Minimum requirements:

### Edge

- unprivileged service user,
- only necessary device rights,
- token file `0600`,
- TLS certificate verification always active,
- no secrets in logs,
- no built-in remote shell mechanism,
- no open HTTP ports for the MVP,
- keep dependencies minimal.

### Cloud

- check node token,
- enforce tenant assignment server-side,
- check camera assignment,
- file size limit,
- content/magic-byte check,
- rate limit per node,
- idempotent ingest,
- no trust in client file names,
- safe server-side path generation.

### Image data

File names/paths are generated server-side.

Names supplied by the client must never be used directly as a storage path.

---

## 25. Updates of the edge runtime

MVP:

- installation as a Python package or clearly versioned bundle,
- update manually via installer/package.

Possible later:

- APT repository,
- signed releases,
- controlled auto-update.

Automatic independent remote code execution should not be part of the first MVP.

---

## 26. Development principle: no code duplication

The existing V4L2 code should not be copied and developed independently.

If `drivers/camera_v4l2.py` is currently too tightly coupled to backend classes, the hardware logic should be extracted.

Possible goal:

```text
motherplant_camera/
├── v4l2.py
├── discovery.py
└── controls.py
```

Build on that:

```text
Backend camera plugin
Camera edge runtime
```

The concrete package position in the monorepo may be decided based on the existing import/packaging structure.

What matters: **one truth for V4L2 behaviour**.

---

## 27. Cloud and local behaviour

### Local mode

With a complete local AutoFlower installation, a USB camera can continue to be attached directly to the local hub and addressed by the existing V4L2 driver.

```text
USB Camera -> Local Hub -> V4L2 Driver -> Media Pipeline
```

No edge node is required for this.

### Cloud mode

A cloud instance has no direct access to USB hardware at the user's site.

There the camera edge node takes over:

```text
USB Camera -> Raspberry Pi Edge -> HTTPS -> Cloud Media Pipeline
```

The Raspberry Pi camera edge node is thus primarily a **cloud feature**.

---

## 28. Why no ESP32 emulation

The Raspberry Pi should not artificially pose as an ESP32 camera.

That would:

- needlessly mix hardware classes,
- hide the Pi's capabilities,
- complicate later diagnosis,
- couple protocol/firmware assumptions,
- create a wrong abstraction.

Instead, ESP32 and Pi cameras share only the common logical goal:

```text
image + camera ID + capture time + authenticated node
```

The cloud then normalizes both into the same media pipeline.

---

## 29. Why no generic edge node at first

It would be tempting to pack sensors, GPIO, MQTT, cameras, local AI and actuation straight into one big Raspberry Pi edge platform.

That should explicitly **not** happen.

MVP scope:

> Camera edge node = USB/UVC camera + capture + spool + upload.

Only when a real additional use case arises can the runtime be extended modularly.

---

## 30. Recommended implementation phases

### WP-EDGE-CAM-01 — Architecture and shared V4L2 core

Goal:

- analyse the existing V4L2 implementation,
- identify backend couplings,
- define a reusable camera hardware core,
- no regression in existing local camera operation.

Result:

- shared V4L2 code,
- the existing backend driver keeps using it.

### WP-EDGE-CAM-02 — Cloud image ingest

Goal:

- implement authenticated image ingest,
- check node/tenant/camera assignment,
- validate JPEG,
- use the existing image storage pipeline,
- handle `capture_id` idempotently.

Result:

- an external edge device can feed an image safely into AutoFlower.

### WP-EDGE-CAM-03 — Minimal Raspberry Pi agent

Goal:

- read configuration,
- detect camera,
- capture a single image,
- write locally to the spool,
- send the image to the cloud.

Still without a complex UI.

### WP-EDGE-CAM-04 — Scheduler and robust queue

Goal:

- interval capture,
- persistent queue,
- retry with backoff/jitter,
- reboot safety,
- storage limit.

### WP-EDGE-CAM-05 — systemd and installer

Goal:

- own service user,
- `video` rights,
- directories,
- systemd unit,
- install/uninstall script,
- document Raspberry Pi OS Lite.

### WP-EDGE-CAM-06 — Health / heartbeat

Goal:

- report camera/queue/upload state,
- cloud can display offline/error state.

### WP-EDGE-CAM-07 — Provisioning UX

Goal later:

- create edge node in the cloud,
- assign camera,
- provide token/pairing in a user-friendly way,
- possibly enrollment code instead of manual config.

---

## 31. MVP

An MVP counts as successful if the following chain works reliably:

```text
Logitech BRIO
      |
      v
Raspberry Pi 4
      |
      | every hour
      v
JPEG capture
      |
      v
persistent local spool
      |
      | HTTPS + node token
      v
AutoFlower Cloud
      |
      v
regular image in media storage + DB
      |
      +--> UI
      +--> Timeline
      +--> Timelapse
      +--> Vision / AI
```

---

## 32. MVP acceptance criteria

### Camera

- USB/UVC camera is found again after reboot.
- Capture delivers a valid JPEG.
- configurable resolution works.
- Warm-up behaviour is supported.

### Scheduling

- hourly capture runs for at least 24 hours without manual intervention.
- A reboot does not interrupt the schedule permanently.

### Offline

- The internet can be down for several hours.
- Images are kept locally.
- After the network returns they are uploaded automatically.
- `captured_at` remains the original capture time.

### Idempotency

- the same `capture_id` upload produces at most one logical image record.

### Security

- wrong token -> upload rejected.
- node of another tenant -> foreign camera not writable.
- token does not appear in the log.
- edge service does not run as root.

### AutoFlower integration

- The edge image appears as a normal image in the existing system.
- no separate edge image model needed.
- Timelapse/timeline can use the image.
- The vision/AI pipeline can use the image.

---

## 33. Tests

### Unit tests, edge

- config parsing,
- queue persistence,
- retry classification,
- backoff,
- spool limits,
- idempotency ID generation,
- metadata.

### Unit tests, backend

- node auth,
- tenant isolation,
- camera ownership,
- invalid image,
- file too large,
- duplicate `capture_id`,
- plausible/invalid timestamp.

### Integration tests

- fake JPEG -> edge uploader -> API -> image DB/storage,
- network error -> spool -> later success,
- lost HTTP response -> retry -> no duplicates.

### Hardware test

At least one real reference combination:

```text
Raspberry Pi 4
Raspberry Pi OS Lite 64-bit
Logitech BRIO
```

Test cases:

- reboot,
- replug USB,
- camera not connected at start,
- connect camera later,
- Wi-Fi/LAN outage,
- cloud outage,
- full/nearly full spool partition.

---

## 34. Open design questions

To be decided finally before implementation:

1. Exact API path for image ingest.
2. `multipart/form-data` vs. raw JPEG + metadata headers.
3. Where the reusable V4L2 core lives in the monorepo.
4. Whether scheduling is configured only locally or controlled by the cloud early on.
5. Whether the heartbeat is already MVP or directly after it.
6. Maximum permitted image size in the cloud.
7. Default resolution for known BRIO hardware.
8. Behaviour with a permanently full spool.
9. Packaging: venv/Python package, `.deb` or another installer.
10. How edge runtime versions are made visible in the cloud.

None of these questions changes the basic model.

### State of 2026-09-07 (WP-215 and WP-216)

Decided and built — the reasoning is in the code, not here:

| # | Decided as | Where |
|---|-----------------|-----|
| 1 | `POST /api/v1/ingest/cameras/{camera_id}/images`, `…/nodes/{node_id}/heartbeat` | `backend/api/v1/ingest.py`, `edge/…/uploader.py` |
| 2 | `multipart/form-data` | both sides, one test each |
| 3 | `libs/motherplant-camera` | WP-215 |
| 5 | MVP — the heartbeat is built | `ingest.ingest_heartbeat` |
| 7 | 3840×2160 | WP-215 |
| 9 | venv plus installer | `edge/camera-node/scripts/install.sh` |
| 10 | `Node.extra["edge"]["runtime_version"]`, **not** `Node.firmware_version` | `ingest.ingest_heartbeat` |

**Still open:** 4 (scheduling stays local for now), 6 (`MOTHERPLANT_MAX_IMAGE_MB` is
set to 10; a 4K BRIO capture is ~750 kB — to be decided only with several cameras per
instance and then together with disk space), 8 (behaviour with a permanently full spool is
reported, but not cleaned up).

---

## 35. Guiding decisions

These points are to be treated as architectural requirements unless an ADR deliberately changes them:

1. **Monorepo:** The edge runtime initially stays in the existing `AutoFlower` repository.
2. **Standalone runtime:** The Pi does not run the complete AutoFlower stack.
3. **Cloud focus:** Camera edge is primarily intended for cloud operation.
4. **No ESP32 fake:** The Raspberry Pi is not emulated as an ESP32.
5. **Shared media world:** Edge images become regular AutoFlower images.
6. **Existing node auth:** Reuse `X-Node-Id` + `X-Node-Token`.
7. **Tenant isolation server-side:** Never trust the tenant assignment from the client.
8. **Offline first:** A capture must not be lost on network problems.
9. **Idempotent upload:** A retry must not create duplicate images.
10. **One V4L2 implementation:** Do not duplicate hardware code.
11. **Small MVP:** initially exclusively USB/UVC camera, JPEG, scheduler, queue, upload.
12. **No incoming ports:** Communication edge -> cloud.

---

## 36. Target picture after the MVP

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

AutoFlower thus supports two sensible camera classes:

### Standard

```text
ESP32/M5Stack camera
```

- cheap,
- compact,
- low power consumption,
- direct Wi-Fi device.

### Advanced vision

```text
Raspberry Pi + high-quality USB camera
```

- better image quality,
- better camera controls,
- local persistence,
- robust cloud connection,
- better basis for high-quality AI/long-term analysis.

Both end in the same AutoFlower media pipeline.

---

## 37. Task for the implementing agent

Before writing new code, first read the existing implementation and architecture, in particular:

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

After that:

1. check which existing components are directly reusable,
2. avoid unnecessary parallel implementations,
3. define API/tenant/security boundaries cleanly before the edge code,
4. split the implementation into small work packages,
5. write tests for every new public interface,
6. treat hardware faults and network outages as the normal case,
7. introduce no additional complexity outside the described camera MVP.

The most important product rule is:

> The user should be able to set up the Raspberry Pi with a camera once and then forget about it. An hourly capture must arrive reliably in the cloud even across reboots, USB renumbering and temporary network outages.
