# ADR-0036 — SRT instead of RTSP for a PTZ camera behind NAT, PTZ is no actuator

**Date:** 2026-11-01 · **Status:** partly rejected (see the addendum of the same day
at the very bottom: the SRT video part was withdrawn on the day of introduction, the
PTZ part continues to apply) · **Spec:** §26 · **ADR:** 0030/0031 (previous live view),
0004 (Actuation Gateway) · **WP:** 548

## Context

An OBSBOT Tail Air (PTZ camera with RTSP and SRT output) is to be integrated as a camera
source. The main system runs at Hetzner, the camera at home behind
NAT/CGNAT. In addition the camera is to be remote-controllable by zoom/pan/tilt from the interface,
independent of the OBSBOT app.

The previous live view (ADR-0030/0031) is a rolling single-image stream
(`multipart/x-mixed-replace`), not real video; it was never meant for that, and the
latency/frame rate of a PTZ camera needs more.

## Decision 1: SRT in caller mode instead of RTSP

RTSP is pull-based: a client connects *into* the camera. Behind NAT
that would need port forwarding on the user's home router: unpleasant, insecure, and without
error correction for packet loss over the open internet (RTSP is meant for LAN).

SRT knows a **caller mode**: the camera connects *outbound* to an
SRT listener at Hetzner. No port forward needed, the same property that makes the Camera
Edge Node (§20, ADR-0029) operable behind any router without port forwarding, only
for video instead of still images. In addition encryption and ARQ/FEC against packet loss.

**Server side:** MediaMTX as SRT listener/HLS gateway (`docker/mediamtx/`), as a
separate, replaceable service next to the backend; the backend never sees the video bytes,
only the path name (`Camera.driver_config.srt_path`). The interface's live view goes,
as with the previous camera stream (ADR-0031), past the Next.js rewrite, directly through the edge
proxy to MediaMTX (`/hls/`).

## Decision 2: PTZ via VISCA-over-IP, relayed through the Camera Edge Node

RTSP/SRT carry no control channel. The Tail Air supports VISCA-over-IP (officially documented by
OBSBOT, https://www.obsbot.com/explore/obsbot-tail-air/visca-over-ip),
which needs reachability in the same LAN as the camera.

A Raspberry Pi in the same LAN takes over the relay: the installation stores a PTZ request
(`POST /api/v1/cameras/{id}/ptz`), the Pi fetches it via the same remote-config channel
that WP-547 established for the capture interval (`GET /api/v1/ingest/cameras/{id}/config`,
additively extended by `ptz_command`/`ptz_command_requested_at`), and carries it out locally via
VISCA-over-IP (UDP) (`edge/camera-node/motherplant_edge/ptz.py`).

**No new wake-up mechanism.** Whoever pans a camera practically always watches
at the same time; the existing live-view state (`stream_requested_until`) is
already the right signal. During the live view the node polls every
`fernkonfig.ABRUF_S_DRINGEND` (2 s) instead of every `ABRUF_S` (60 s), instead of building a second
mechanism parallel to the wake-up call from WP-450/ADR-0034.

**Known latency limit, knowingly accepted:** the Pi has no incoming port
(§20); it asks instead of being addressed. PTZ is thus step control at one-second intervals, no
joystick with a sub-second feel. That is a limit of the
existing security architecture, no implementation detail that one "quickly
improves" later.

## Decision 3: PTZ is no actuator in the sense of ADR-0004

According to `media/camera.py` a camera is a source, not an actuator: it has nothing
to switch that acts on the installation. A PTZ movement moves hardware (motors in the
camera) but **not** climate or plant. It therefore does **not** run through the
Actuation Gateway/safety policy engine but via a separate, lean path
analogous to `capture()` or `capture_requested_at`.

## Consequences

- New driver type `obsbot_tail_air_srt` (`drivers/camera_obsbot_tail_air_srt.py`):
  `remote=True` (like `camera_edge`, the hub never polls `capture()`) and `ptz=True`
  (new `CameraPlugin` property).
- Two new, nullable columns on `Camera`: `ptz_command`, `ptz_command_requested_at`
  (migration `0081_camera_ptz_command.py`), the same timestamp-instead-of-state pattern
  as `capture_requested_at`, no queue.
- MediaMTX as a new, optional service (`docker-compose.yml`, profile `srt-camera`),
  does not start with the normal stack because most installations have no such
  camera.
- The VISCA byte sequences in `ptz.py` are **not verified on real hardware**: two
  circulating UDP encapsulation variants found, no binding specification. Cross-check before
  first real use (module header of `ptz.py`).
- This decision is **not** transferred to the multi-tenant overlay (`docker-compose.
  instance.yml`, ADR-0025); MediaMTX is so far a host singleton, not a
  service per instance. A second PTZ camera on a cloud host needs a decision of its own.

## Addendum (01.11., verified with real hardware): SRT relay in front of MediaMTX

Confirmed on the real Tail Air: in SRT caller mode it always sends the configured
**host name** (`seed.autoflower.io`) as the SRT stream ID, regardless of what is entered in the
app's "Stream ID" field; a firmware quirk, reproduced several times
(app/camera restart, field set anew, with/without prefix `publish:`, always
the same result). MediaMTX strictly requires `action:pathname[:query]` as the stream ID
and rejects every other form with `invalid stream ID`; there is no setting that
softens that (the SRT protocol itself enforces no format, that is a
MediaMTX convention of its own, see `bluenviron/mediamtx` issue discussions on
Blackmagic encoders with the same basic problem).

**Solution: a small SRT relay in front of MediaMTX** (`docker/srt-relay/`, `srt-live-transmit`
from `srt-tools`, pure byte copying without transcoding). It accepts the camera on the
public port, **ignores its stream ID completely** and registers with
MediaMTX (now reachable only locally) with the right one. Consequence: per
SRT camera a relay instance of its own with its own public port; for the
normal case (one camera) simpler than a relay that would have to distinguish several cameras by
a feature the camera does not reliably send along.

## Addendum (01.11., on the same day): SRT video rejected, back to USB/UVC

Even with the relay fix and the SRT latency buffer raised to 4000 ms (against
packet loss) the link Pi → Hetzner remained unstable: recurring
multi-second delay spikes, the TS stream could afterwards no longer be parsed
error-free at MediaMTX, the stream broke off after a short time, reproducibly, even
after reducing the camera resolution to 720p. A bufferbloat/capacity limit of the
specific home connection, no software error that more tuning could solve.

**The user's decision: reject SRT video entirely, back to the proven
USB/UVC path** (like any other edge camera, `camera_edge` driver pattern); no
real video any more, but reliable and independent of upload bandwidth.
Removed: `docker/mediamtx/`, `docker/srt-relay/`, the `/hls/` nginx location, the
`srt_forward.py` edge service, `POST /api/v1/cameras/{id}/watch`, `hls.js` in the
frontend. **Not removed, deliberately at the user's request:** the PTZ remote control
(VISCA-over-IP); independent of the video transport path, it remains via
`motherplant_edge/ptz.py`, now combined with USB/UVC image capture on the
same (or a second, see [`CAMERA_EDGE_NODE.md`](../CAMERA_EDGE_NODE.md) §18a) Pi instance.

The `obsbot_tail_air_srt` driver (`drivers/camera_obsbot_tail_air_srt.py`) stays as a
driver name (a rename would have orphaned the existing camera row)
but in content now delivers the same contract as `camera_edge`, only additionally
`ptz=True`. Two backend columns (`Camera.ptz_command`, `ptz_command_requested_at`,
migration `0081`) and the `POST /cameras/{id}/ptz` endpoint remain unchanged in
operation.
