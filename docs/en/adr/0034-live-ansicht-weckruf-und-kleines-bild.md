# ADR-0034 — Live view: wake-up call via long poll and a small live image

**Date:** 2026-09-19 · **Status:** accepted · **Spec:** §20, §24, §49 · **ADR:** 0029, 0030, 0031 · **WP:** 450

## Context

In the cloud variant it took up to a minute for the first image of a camera on an
edge node to appear in the live view (ADR-0030, "The first view takes up to a minute").
Measured on 2026-09-19 on the Pi `edge-zelt-01` (Logitech BRIO, `site-001`):

* **Waking up:** the node learns only at the configuration fetch (`ABRUF_S = 60`) that someone is
  watching: on average 30 s, in the worst case 60 s.
* **Image size:** a live image was captured with the values of the hourly capture
  (3840×2160, 15 warm-up frames): about 2 s capture and upload, over 1 MB per image.
* **Interval:** a blocking loop with `TICK_S = 5` s.

A camera on the hub is not affected (the backend captures itself), which is why the local variant
feels good.

## Decision

1. **Wake-up call via long poll.** New endpoint `GET /api/v1/ingest/cameras/{id}/stream-wait`
   (`?bekannt=<time>&timeout=<s>`). It answers as soon as `stream_requested_until` changes
   relative to `bekannt`, at the latest after `timeout` (at most 25 s) with the unchanged
   value. The installation looks into the camera's row once per second for this. The node thus holds
   a short request open, still **no open port on the Pi**, no new dependency,
   the same check chain (token, node, camera belongs to the node) as `config`.
2. **A background thread on the node** (`motherplant_edge/weckruf.py`, stdlib `threading`, own
   HTTPS connection). It does only one thing: ask and wake the main loop via an `Event`.
   The service otherwise remains single-loop and blocking (ADR-0030, point 2).
3. **A small live image** with its own values (`live:` in the node configuration; default
   1280×720, 3 warm-up frames), and an **interval of 1 s** as long as someone is watching
   (`live.tick_seconds`, lower limit 0.2 s). Without a viewer `TICK_S = 5` stays.
4. **Backward compatible:** If an older installation answers three times with 404/405, the thread
   gives up; the configuration fetch remains the way. If the wake-up call fails, the live view is as
   slow as before but not broken (Local First, §1).

## Expectation (not yet measured on the real node)

First image after about 2–4 s instead of up to 60 s; after that about one image per second, provided the
camera tolerates two captures in quick succession (on the BRIO at 4K
`VIDIOC_REQBUFS: Device or resource busy` occurred, see `CameraConfig.timeout_seconds`).

## Rejected alternatives

* **MQTT wake-up call.** The broker exists per instance, but the Pi would need `paho-mqtt` and
  broker credentials, exactly the dependency §24 wants to avoid (ADR-0027 names the
  camera ingest expressly as an HTTPS exception).
* **Shorter configuration fetch during the view.** Does not help the first image; the fetch
  runs precisely *before* the node knows someone is watching.
* **Real video (WebSocket, WebRTC, go2rtc).** Still rejected (ADR-0030, A/B): a big
  rebuild for one tent. Remains open as an undertaking of its own, should one image per second not suffice.
* **A held chunked POST for more images per second.** Like ADR-0031 it needs a dedicated
  nginx `location` without request buffering; sensible only if 1 image/s is measured to be too little.

## Consequences

* **The Pi gets the change only after an update of the edge software** there. The installation
  remains compatible with old nodes (the field and the endpoint are additive).
* An open wake-up call holds one request per node open for up to 20 s and reads one row per second:
  negligible, but to keep in view with very many nodes per instance.
* The path runs through the Next rewrite (30 s default, ADR-0031); the 25 s maximum wait stays
  below that. A longer wait would need a `location` of its own like `/stream`.

## Addendum (WP-451): scaling the wake-up call

The first version polled the camera row once per second and held the request's
database connection for up to 25 s while doing so. With `database_pool_size = 10`, a few
waiting cameras of one instance would have filled the pool. Changed:

* **Waking via memory.** `StreamHub.anfrage_melden()` sets an `asyncio.Event` per
  camera as soon as the live view is opened or refreshed; `stream-wait` waits for it.
  No query when idle. A re-check every 5 s catches what memory does not know
  (several backend processes).
* **Connection back immediately.** After the check the endpoint calls `session.rollback()`; every
  re-read runs in a short session of its own. Test:
  `test_a_waiting_node_does_not_hold_a_database_connection` (fails without the fix).
* **The frontend ends the view after 10 minutes** by itself; a forgotten tab would otherwise
  permanently pull one image per second from the node.

Classification: instances are isolated per customer (ADR-0025), so the load grows with the number of
cameras per instance, not with the number of customers.
