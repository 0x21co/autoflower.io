# ADR-0029 — The edge node fetches its settings, the installation does not push them

**Date:** 2026-09-07 · **Status:** accepted · **Spec:** §9.4, §20, §24, §26 · **WP:** 233

## Context

A camera on a Camera Edge Node could not be adjusted from the interface. The
installation had the values (`Camera.controls`, `controls_night`, night window), the Pi read
its own file, and in between there was nothing. Whoever changed the focus changed nothing,
without an error message. On 2026-09-07 that cost an evening of troubleshooting over SSH, and
it affects every delivered Pi equally: all start with the same focus value
from `config.example.yaml`, which was measured on a different setup.

Three possibilities:

**A: The installation pushes.** The hub calls the Pi when something changes. Immediately effective,
no polling interval, no unnecessary traffic. The price: the Pi needs a reachable
port. That contradicts §20 ("no open port on the node") and §24, and turns operation
behind an ordinary router into a port-forwarding exercise. For a customer who puts
a Pi in the tent, that is the point where setup ends.

**B: The node asks.** It talks to the installation regularly anyway (upload, heartbeat).
One more fetch costs one HTTPS request per minute. The price: a change
does not take effect immediately but within a minute.

**C: A permanent connection (WebSocket, MQTT).** Immediately effective **and** without an open
port. The price: a held connection that breaks and has to be rebuilt,
a second transport path next to HTTPS (ADR-0026 has just decided that for the ingest),
and one more state that can be wrong. For a setting that rarely changes,
that is a lot of machinery.

## Decision

**B.** The node fetches `GET /api/v1/ingest/cameras/{id}/config`, at most every 60
seconds, with the same node token and the same check chain as for the image ingest.

**The boundary between the two sides is about content, not technical:**

| The installation determines | The node determines |
|---|---|
| Image settings (`controls`, `controls_night`) | Device identifier (`device_key`) |
| Night window | Resolution, warm-up frames |
| Whether the camera runs (`enabled`) | Capture interval (WP-218) |
| Whether a test photo is pending | Time limits, queue |

What someone sees in the image and judges belongs where they see it. What is attached to
the device plugged in there stays there; nobody in a browser can know a resolution
better than the camera.

**A requested test photo is a timestamp, not a switch.** A `bool` would have to be reset by the
node after the capture; a node without a connection would then capture
again every round. Only the installation writes; which state it has handled is remembered
by the node itself. The writing path thus has exactly one direction.

**The last known state survives.** It lies as a file next to the queue. A
network outage must not throw the camera back to factory settings; Local First (§1)
means the node keeps working without the installation, with what applied last.

## Consequences

**A change takes effect within a minute, not immediately.** That is the waiting time a
customer feels when focusing, and the reason why the button there is called "Request capture"
and not "Capture now". If it is felt to be too long during setup,
the shorter interval is a number and no architectural change; the direction remains.

**The installation cannot query the node.** Which controls the camera knows and
which resolutions it can do is known only to the node. For a remote camera the interface therefore offers for now
a free name/value form instead of real controls. The way back for that is
the heartbeat (WP-234): the same direction, the same decision.

**The path applies to every remote camera, not only the Pi.** That is why the
property is on the driver as `CameraPlugin.remote` and not as a query for
a driver name in the endpoint.

## What is thereby obsolete

The comment in `drivers/camera_edge.py` that values in the database would be "a second
version nobody reads". That was accurate and is now reversed: the
database is the authoritative version, the node fetches it.
