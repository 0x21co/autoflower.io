# ADR-0026 — First flash in the browser, measurements over HTTPS

**Date:** 2026-09-06 · **Status:** accepted · **Spec:** §6, §45, §49, §58, §77.2
· **WP:** 186a–d · **Decided by the user on 2026-09-06**

## Context

ADR-0025 decided on form B: the node sits on the customer's WLAN and talks over a
public line to its instance. Two questions remained open there, and WP-186
did not answer them but only wrote down the possibilities.

**Question 1: how does a node get firmware and credentials?** ADR-0024 runs the
first flash via the customer's hub. **A customer in form B has no hub.** The
setup wizard (WP-166) runs in the browser against the backend, and the backend accesses
`/dev/ttyUSB*` via `drivers/esp32_serial.py`; a backend in the data center
has no USB socket. Thus **both** existing ways are missing, and pre-flashed nodes are not supposed
to exist (ADR-0025, decision 5).

**Question 2: what does the node send over?** ADR-0025 decision 4 fixes MQTT over TLS with
credentials per node and broker ACL. The precondition for that is WP-038b, and that has been open since
ADR-0008.

On 2026-09-06 the first customer instance went into operation on `<VPS-IP>` (WP-190).
Three things became visible that support this decision:

* **The HTTPS ingest has long been built.** `POST /api/v1/measurements` accepts a batch,
  checks `X-Node-Token` (ADR-0008), answers with 202 and a balance instead of
  an error, and limits to `MOTHERPLANT_INGEST_MAX_PER_MINUTE` values per minute and
  node (WP-183b, 429 above it).
* **The MQTT path was dead on the customer machine** and nobody noticed: the only
  published port of every instance is 8883, the TLS listener switches on only with
  existing certificates, and no script generates those on a cloud machine.
  `instance.sh pruefen` reported green the whole time because it checks only HTTP.
* **The house CA is one for all instances** (mount `../certs` is not per-instance).
  With the second customer two customers share a server certificate.

## Decision 1: The first flash runs in the browser via Web Serial

The customer opens the setup of **their own instance**, plugs the node into their
notebook and flashes from the browser. **A notebook is presupposed**, expressly
fixed by the user on 2026-09-06, and thus the restriction of
`navigator.serial` (Chromium, only over HTTPS) is a known condition and not a defect.

**What does not happen is the point:** the whole setup flow is **not** built
a second time in TypeScript.

1. **What is flashed is the factory image** that already exists
   (`GET /api/v1/firmware/releases/{id}/factory`). The same for every customer, **with no
   secret in it**. That is a byte-writing operation, no domain logic.
2. **Configuration happens via the same serial text interface** that has been proven on
   real hardware since WP-176/177: `LIST`, `SET <key> <value>`, `UNSET`, `CHECK`, `SAVE`, then
   restart and read the MAC. The browser is a second **transport**, not a second flow.
3. **The grammar stands in one place** (prefix, marker, acknowledgment verbs, deadlines,
   line limit) in `backend/devices/node_protocol.py`, from which the TypeScript version
   is generated and compared with it (`scripts/node_protocol_check.py`, in `check.sh`).
4. **The sequence remains code, in both players**, and is held together by a
   **recorded conversation**
   (`backend/tests/fixtures/node_setup_conversation.json`) that both must
   follow line by line.

Points 3 and 4 are the answer to the objection in WP-186 ("two versions of the same
flow, and nothing keeps them equal"). It carries weight because the repository has already taken on this debt
once: the pin check stands in C++ **and** in Python, and
`drivers/esp32_simulation.py` notes in its header that nothing enforces that they stay
equal.

> **Corrected on 2026-09-06, on the day of the decision.** Here it first said "the
> sequence stands as data in one place". **That was the worse design.** The
> flow is `SET`* → `CHECK` → `SAVE`, except on contradictions, with cleaning the line
> before every command and an acknowledgment check; that is control flow, not configuration.
> As a file it would be configurable domain logic and thus untestable domain logic: a flow
> that comes from a file has no place left where one reads it. What is shared is the
> grammar (point 3); the sequence is held together by a golden test (point 4), and it
> checks behavior instead of implementation.

### Rejected

**a. A small tool at the customer's.** A second piece of software to deliver with its own
signing, its own update path and three operating systems, for a process of one
minute per node. The most expensive option per use, and it has the longest
tail: who signs, who updates, who supports it on a macOS from 2019.

**b. SoftAP and portal on the node.** Would be the most elegant way: no cable, no browser API,
and WLAN data never passes through a foreign process. **It does not exist in the firmware
today** (checked on 2026-09-06: no `softAP`, no captive portal). It would be new firmware
in exactly the area where headroom is tight: 76.9 % used, two
app partitions of 1.31 MB each, and OTA needs both. Remains a possibility if Web Serial
proves too cumbersome; then as an ADR of its own, not on the side.

**c. Form B presupposes a hub for the setup.** Honest, and contradicts the
purpose of form B: then we deliver hardware, own it and support it.

## Decision 2: In form B the nodes send over HTTPS, not over MQTT

`POST /api/v1/measurements` with `X-Node-Token`. **That reverses decision 4 of ADR-0025 for
form B**; for form A, MQTT remains the way unchanged (`docs/MQTT.md` is not
touched).

**Why:**

* **The endpoint and its limits exist.** Token check per node, rate limit per node
  behind the check, partial acceptance with balance. None of it has to be built.
* **WP-038b drops out for form B.** Credentials per node and a broker ACL are the
  named precondition of the MQTT path and unbuilt. Acceptance point 2 of WP-186 ("a
  node's credentials give no access to another") is trivially
  met with HTTPS: there are no topics, and a token belongs to one node.
* **Everything over 443.** No port from 8883 per instance, no firewall line per customer, no
  port list that grows with the number of customers.
* **No trust anchor that we have to distribute.** The node trusts the public
  Let's Encrypt root, not our house CA. That removes the finding from WP-190 that one
  CA applies to all instances, and with it the question of what happens when a customer has it.
* **The firmware already links HTTPS** (`firmware/esp32/src/ota.cpp` for OTA). The sender
  does not come on top of a TLS-free device.

**The price, expressly:**

* **Two ingest paths**, MQTT for form A and HTTPS for form B. The driver boundary for that
  exists, but there are two paths to check, and the second has to go into the simulation driver
  (§49).
* **The node needs a clock.** With a batch carrying its own timestamps, its
  time counts, not the receive time. **A node without NTP delivers nonsense that looks like a measurement**;
  that is point 4 from WP-186 and becomes more urgent through this decision,
  not smaller.
* **HTTP has no delivery guarantee like a broker with QoS.** Retrying is therefore done at the node.
  What is **not** needed in doing so is stated below in the correction.

> **Corrected on 2026-09-06, while building WP-186a.** Here it said a batch needs an
> **idempotency key**, otherwise the first hiccup would produce duplicate values. **That was wrong,
> and because I had not read the data model.** `Measurement` has the
> primary key `(time, sensor_id)`, and `sensors/ingest.py` writes with
> `ON CONFLICT DO UPDATE`: a batch sent again overwrites itself. The
> comment there even names the reason: "MQTT delivers at-least-once."
>
> **The uniqueness is already in the data model**, so the node needs no second
> key beside it. **One condition remains and thereby becomes more important:** the node must
> **send its own timestamp along**. Without it the server inserts `now()`, and
> the same value gets a new time on every retry; then they are duplicates after all,
> just under a different name. That is point 4 of WP-186 ("time"), and it is the actual
> requirement.

## Consequences

* **ADR-0025 decision 4 no longer applies to form B.** It stays for form A; the
  reasoning there remains worth reading because it names the price.
* **ADR-0024 remains valid and gets its third way.** "No portal, because the
  first flash runs via the hub" becomes "via the hub **or** via the customer's
  browser". Pre-flashed nodes still do not exist: the factory image is the same
  for everyone and contains no secret.
* **WP-186 is split** (186a–d). The transport is checkable without hardware and comes
  first; the browser part needs a board on the cable and belongs on the hub.
* **`docs/CLOUD.md` loses the MQTT port from the firewall list** as soon as form B no
  longer speaks over 8883. As long as an instance offers both, it stays.
* **`instance.sh pruefen` still checks only HTTP**, and from now on that is right because
  HTTP is the nodes' path. Before it was a gap (WP-192).
* **The restriction belongs in the product description, not in a footnote:** setting
  up a node needs a notebook with a Chromium browser. A customer with only
  a phone cannot carry it out.
