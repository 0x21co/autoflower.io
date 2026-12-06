# MQTT interface

Binding topic and payload format between grow nodes and hub (Spec §6, §45).

The basis is the example from Spec §45. What is left open there (payload format, QoS,
retained flag, availability message) is defined here. Nodes and hub must refer to
**this** document, not to the code.

## Topic tree

The root is configurable (`MOTHERPLANT_MQTT_BASE_TOPIC`, default `grow`).

```
grow/{grow}/node/{source}/{quantity}        measurement         node → hub
grow/{grow}/node/{source}/status            heartbeat           node → hub
grow/{grow}/node/{source}/available         availability        node → hub  (retained, LWT)
grow/{grow}/node/{node_id}/ota              firmware update     hub  → node

grow/{grow}/device/{device}/state           device state        node → hub  (retained)
grow/{grow}/device/{device}/available       availability        node → hub  (retained, LWT)
grow/{grow}/device/{device}/set             switching command   hub  → node

grow/{grow}/hub/status                      hub heartbeat       hub  → nodes (retained)
```

### `{grow}`

The **sequence number** of the grow, three digits with leading zeros: `001`. That is how
it appears in Spec §45, and a number is easier to configure on an ESP32 than a
UUID. The full UUID is also accepted, which is handy when debugging.

**Moving to a new grow:** If a node still sends under the grow segment of an earlier grow, the
value is nevertheless assigned to the sensor if source (node ID or zone key) and quantity match exactly one
sensor. With several matches the value stays unassigned (`unresolved`). The topic should still be
switched to the new grow at some point.

### `{source}`

The origin of a measurement. It is resolved in this order:

1. a node with this ID (`node-01`)
2. a zone with this key in the given grow (`canopy`)

So both `grow/001/node/node-01/temperature` and
`grow/001/node/canopy/temperature` work; the latter is the form from Spec §45.

### `{quantity}` and `{device}`

`{quantity}` is the ID of a sensor type (`temperature`, `humidity`, `co2`), that is, a
database entry, not a fixed list (Spec §7). `{device}` is the device ID from the
device registry (`exhaust-main`, Spec §10).

## Payloads

### Measurement

Two forms are allowed. A small node may use the simple one:

```
25.4
```

The full form corresponds to Spec §14 and is preferred because it brings the time
of the measurement rather than the time of receipt:

```json
{
  "value": 25.4,
  "timestamp": "2026-09-14T14:42:17Z",
  "unit": "celsius",
  "quality": 0.98
}
```

`unit` is optional but checked: if it differs from the unit of the sensor type,
the value is **rejected**. A value sent in Fahrenheit and stored as Celsius
could no longer be recognized later.

Several values in one message are also allowed; with twenty sensors on
one node, twenty individual messages are wasteful:

```json
{
  "timestamp": "2026-09-14T14:42:17Z",
  "measurements": { "temperature": 25.4, "humidity": 57.8, "co2": 618 }
}
```

Then the topic is `grow/001/node/canopy` without `{quantity}`.

### Device state

```json
{ "power": true, "output": 47.0, "power_w": 40.1 }
```

`retained`, so that the hub knows the state after a restart without switching.

### Switching command

```json
{ "power": true, "output": 55.0 }
```

Short forms for simple firmware: `55` (percent), `"ON"`, `"OFF"`.

After execution the node **must** publish `.../state`. The hub waits for this
confirmation and reports a timeout as `DeviceUnavailableError`; a command without
feedback does not count as executed.

### Firmware update

```json
{
  "version": "1.5.0",
  "url": "http://192.168.1.50:8000/api/v1/firmware/releases/<id>/binary",
  "sha256": "<64 hex characters>",
  "signature": "<DER signature, hex>"
}
```

Triggered via `POST /nodes/{node_id}/ota` (WP-039b, ADR-0018), not automatically: a
rollout is a deliberate action, not a side effect of a registered release. Unlike
the switching command, the topic contains `{node_id}` instead of `{source}`: an update is
addressed to exactly one firmware installation, not to a zone.

`sha256` and `signature` refer to the same checksum: `signature` is the
ECDSA signature (P-256, DER) over the raw 32-byte digest that `sha256` carries as hex,
not over the binary file again. The node verifies the signature **before** any
byte of download; without a valid signature `url` is never requested
(`firmware/esp32/src/ota.cpp`). The public key for it has been in the node's NVS since WP-166a
(`SET ota.public_key <hex>`, `node_config.h` supplies only a preset);
`GET /api/v1/firmware/signing-key` returns it as `public_key_hex`. **A node without a
key explicitly rejects the update** instead of discarding it silently: otherwise
a rollout that skips a node would look like a network problem.

Not `retained`: a node that connects later should not retroactively
get an update that was intended for a specific moment.

### Availability and heartbeat

`.../available` carries `online` or `offline`, `retained`, and is registered as the **Last Will**
of the node connection. If the connection drops, the broker itself sets the topic
to `offline`.

`.../status` is the periodic heartbeat of the node:

```json
{ "uptime_s": 84213, "firmware": "1.4.3", "rssi": -61, "free_heap": 142000 }
```

If it is absent for longer than `Node.heartbeat_timeout_s` (default 60 s), the node counts as
offline (Spec §37).

**These two topics are also the registration.** A node that the hub does not yet
know is created on the first `.../status` or `.../available`
(`_handle_node_meta` in `backend/devices/telemetry.py`) and appears afterwards in
`GET /nodes`. There is no other way, in particular no `POST /nodes`; the
hardware is the truth about its own existence. Before a node has reported,
no sensor can refer to it: `POST /sensors` rejects an unknown
`node_id`.

`grow/{grow}/hub/status` is the opposite direction: the hub reports periodically. If
it is absent, the node runs its local fallback profile (Spec §36); that is the only
safeguard that still applies when the hub fails.

## QoS and retained

| Topic | QoS | Retained | Reason |
|-------|-----|----------|--------|
| Measurement | 0 | no | At a 10-second interval a lost value is uncritical. QoS 1 would double the traffic and burden the broker on a Pi. |
| Device state | 1 | **yes** | The hub must know the state after a restart without switching. |
| Switching command | 1 | **no** | Must arrive. Retained would be dangerous: a node would execute the last command again when connecting, possibly days later. |
| Availability | 1 | **yes** | Must carry the current state, also for a hub connecting later. |
| Heartbeat | 0 | no | The next one comes soon. |
| Firmware update | 1 | **no** | Must arrive, same reasoning as for the switching command. Retained would have a sharper consequence here: a newly connected node would execute an update again that it installed long ago. |

## Node discovery

An unknown node that publishes is created as a `Node` with status `offline`
and triggers an event. **Devices are not registered automatically**;
Spec §10 requires a deliberate registration with limits and zone. The hub can
suggest them, the user has to create them.

Sensors are not created automatically either. A measurement without a matching
sensor is rejected with the reason `unknown_sensor` and counted: visibly, not
silently discarded.

## Security

For development the broker runs open (`allow_anonymous true`), a decision made
so that a fresh installation works after the first `docker compose up` (ADR-0001).

In operation Spec §58 applies, and two of the three parts are in place:

* **User and password** (WP-038b): set `MQTT_PASSWORD`, and the broker rejects anonymous
  connections and the hub logs in with the same values.
* **TLS** (WP-038c1): `scripts/certs.sh` generates its own CA and a server certificate;
  if the files are in `certs/`, the broker offers **8883 in addition to 1883**. The hub
  is switched over with `MQTT_TLS=8883`. Instructions in
  [`DEVELOPMENT.md`](../DEVELOPMENT.md#mqtt-über-tls-wp-038c1) (German): **the nodes must know the CA
  beforehand**, otherwise they fall silent after the switch.
* **One token per node** so far applies only to the HTTP ingest (ADR-0008). Over MQTT a node
  identifies itself with the broker credentials, not with its own token; `Node.token_hash`
  is intended for it but not connected.

## Example

A node in the canopy publishes every ten seconds:

```
grow/001/node/canopy           {"measurements":{"temperature":25.4,"humidity":57.8}}
grow/001/node/canopy/status    {"uptime_s":84213,"firmware":"1.4.3","rssi":-61}
```

The hub switches the exhaust:

```
grow/001/device/exhaust-main/set     {"power":true,"output":55.0}
```

The node confirms:

```
grow/001/device/exhaust-main/state   {"power":true,"output":55.0,"power_w":48.2}
```
