# ADR-0030 — The live view is a chain of rolling single images, not a video stream

**Date:** 2026-09-10 · **Status:** accepted · **Spec:** §20, §24, §26, §49 · **WP:** 256

## Context

In addition to the hourly interval capture, the user wanted to be able to view a
live image of their tent camera at any time in the admin interface, on demand, not
running permanently. The camera today hangs on a Camera Edge Node (WP-216/218), that is,
on a Raspberry Pi without an open port (§20, §24, ADR-0029).

Three properties of the existing path determine what is possible here at all:

1. **A Pi has no open port.** ADR-0029 decided that for settings:
   the node asks, the installation does not push. The same boundary applies to image data; an
   installation cannot "call" a remote camera and ask it for a video.
2. **The edge node is deliberately single-loop and blocking**
   (`edge/camera-node/motherplant_edge/main.py`), without `requests`/`httpx`/`asyncio`, with
   `urllib` from the standard library (§24: keep dependencies minimal, operation on
   Raspberry Pi OS Lite). One pass every `TICK_S` = 5 seconds handles fetching,
   capturing, uploading, cleaning up, heartbeat, one after the other, blocking.
3. **ADR-0029 has already examined and rejected a permanent connection (WebSocket/MQTT) for
   settings**: "a lot of machinery" for something that rarely changes. For
   real video such a connection would no longer be a convenience but a precondition:
   a continuous image stream cannot be built smoothly from `urllib` single requests out of a
   5-second loop without rebuilding the node into a completely different,
   concurrent service.

## Decision

**The live view is a chain of single JPEGs, no video codec, no WebRTC.**

* A viewer opens `GET /api/v1/cameras/{id}/stream`. The response is
  `multipart/x-mixed-replace`, displayable natively by any browser as an `<img>`, without
  player code of its own in the frontend.
* For a camera on an edge node: opening sets `Camera.stream_requested_until`
  to `now + 90s` and refreshes that time every 20s as long as the response
  stays open. The node reads the value via the already existing configuration fetch
  (`GET .../config`, at most once per minute, ADR-0029) and, as long as the
  time lies in the future, sends a single image to `POST .../stream-frame` on **every**
  pass (every `TICK_S` = 5s): no new interval, no held connection,
  one more line in the existing pass.
* For a camera on the hub: the same behavior, for consistency; a loop of its own in the
  backend process captures an image every 3s (`_lokale_aufnahmeschleife`),
  without keeping the driver permanently open (the same decision as in
  `media/capture.py`: an open USB connection is the state that eventually hangs).
* **No image is stored.** A live frame reaches `media.stream.StreamHub`, a
  pure in-memory distributor without history, and vanishes as soon as nobody is watching.
  The image table (§26) stays unchanged: timelapse, gallery and comparison
  see not a single live frame.

**The achievable frame rate is thus deliberately low**: one image every 3–5 seconds,
no video at 15–30 fps. That is no interim solution but the consequence of
points 2 and 3 above: a real video stream would need a fundamentally different,
concurrent edge node (threads or `asyncio`, a held connection), a
change ADR-0029 did not enter into for good reason, and which this WP does not make up
on the side.

## Rejected alternatives

**A: WebSocket relay with a real video stream.** Immediate effect, smoother image. Needs
a concurrent edge node (threads/`asyncio`) and a permanent connection
between node and hub, both a rebuild of the edge runtime core, not an
additional feature. Rejected: effort and risk are out of proportion to "look
on demand at what is currently happening in the tent".

**B: WebRTC.** Solves the problem of the opposite direction (Pi without an open port) more elegantly
than a plain relay but needs a signaling server, STUN/TURN and a
WebRTC-capable library on the Pi, exactly the kind of dependency §24
wants to avoid, for a device that has so far managed entirely without.

**C: A hard-wired, high-frequency special fetch only for the streaming phase.**
As soon as a view is open the node would ask for configuration much more often than once per
minute. Rejected because it introduces two fetch intervals for the same question
(ADR-0029 knows exactly one) and has no advantage over the chosen solution: the
actual frame rate depends on `TICK_S` anyway, not on the configuration fetch.

## Consequences

**The first view takes up to a minute.** A node learns only at the next
configuration fetch (at most 60s, ADR-0029) that someone is watching. After that
images follow at the `TICK_S` rhythm (5s). That is the same waiting time that ADR-0029 has
already decided to be acceptable for settings changes, for the same reason:
no open port on the Pi.

**A live view without a viewer costs nothing.** `StreamHub` holds no image without
subscribers, and a camera on the hub runs its capture loop only as long as at least
one viewer is watching (`StreamHub.abonnieren_mit_lokalem_lauf`).

**A real video is a separate, considerably larger undertaking**, should the user
later want more than a rolling still image; it would need a concurrent
edge node core and would not contradict ADR-0029 but supplement it (the
configuration question would stay unchanged; only the image transport would get a second,
held path). This ADR does not anticipate that.
