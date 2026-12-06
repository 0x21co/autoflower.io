# ADR-0024 — A new node is flashed by the hub, not by the browser

**Date:** 2026-09-05 · **Status:** accepted · **Spec:** §2, §49, §58, §77 · **WP:** 166


> **Addendum 2026-09-06 (ADR-0026):** There is now a **second** way for the
> first flash, via **Web Serial in the customer's browser**, because a customer in form B has no
> hub and a backend in the data center cannot reach `/dev/ttyUSB*`. This ADR otherwise
> remains valid, and the sentence that could have overturned it still applies: **there are
> no pre-flashed nodes.** The factory image is the same for all customers and contains no
> secret; the token arises in the browser and goes directly onto the node.
>
> **The title is thereby only half right, and it stays anyway.** A
> decision does not get better by smoothing its heading afterwards; whoever reads
> "not by the browser" and skips the addendum has overlooked the date, and
> that is a smaller evil than an ADR whose history can no longer be read. What
> applies is stated here and in ADR-0026.

## Context

Commissioning an ESP32 today presupposes a developer computer: clone the repository, fill in
`include/secrets.h` and `include/node_config.h` by hand, install PlatformIO,
`pio device list`, boot mode, port choice (user manual A.7,
`docs/DEVELOPMENT.md`). The OTA update **afterwards** is built (WP-039a/b); what is missing is the
first step.

The operator's requirement is narrowly framed and leaves little room: *no terminal,
no copying files back and forth; connect the device, the interface does the rest.*

**The supporting premise: the user buys bare ESP32s at retail** (confirmed on
2026-09-05). A factory-new chip is empty; it cannot open a WLAN because the
software that would do so is not on it yet. **Every node must therefore at least once
be on a cable**, and if it hangs there anyway, it can receive the WLAN credentials
at the same time. This premise is the reason why no access point with a form is built
below; it is to be checked before anyone adopts the decision.

Three ways were up for choice (WP-166, criterion 1):

1. **Web Serial in the browser**: the ESP32 hangs on the user's computer, `esptool-js`
   flashes from the page.
2. **Flashing from the hub**: the ESP32 hangs on the hub via USB, the backend flashes.
3. **Pre-flashed nodes** with pure WLAN onboarding.

## Decision

**The hub flashes (way 2).** The ESP32 is plugged into the hub via USB; the interface only
triggers the process. Way 3 shifts the task into procurement and does not
answer it. Way 1 remains possible and is not blocked by this decision (see
"Consequences") but is not the first expansion.

Three points were decisive, none of them convenience.

**Web Serial requires a secure context.** `navigator.serial` exists only under HTTPS
or on `localhost`. By default the installation runs under `http://<local-IP>:3000`; the
TLS profile is opt-in and presupposes a public hostname (ADR-0017). Way 1
would thereby have made **TLS a prerequisite for connecting a sensor**, and
for an installation without a domain that means either a self-signed certificate with a
browser warning or no way at all. That is the reversal of "Local First" (§2, ADR-0001):
a core setup process would depend on an internet certificate authority.

**Way 1 would have forced a secret out of the API.** The node needs the
broker credentials. If the browser flashes, the hub has to give them to it, a deliberate break
with §58, which otherwise applies uncompromisingly in this repo (`api/v1/notifications.py` does not
even mask the first four characters of a token). If the hub flashes, the credentials never leave
the server. The same applies to the private part of the firmware signing
and to the binary itself.

**"Remote" falls in favor of the hub, not against it.** With way 1 the ESP32 hangs on
the computer on which the browser runs; remote maintenance is excluded, someone on site
has to operate the interface. With way 2 it suffices that anyone plugs in the cable; the
process can be triggered from a phone or remotely. For later support
of a customer installation that is the only usable way.

## The USB passthrough is not a new problem

The obvious worry with way 2, a device that is plugged in only after the container
has started, is already solved in this installation, for the USB cameras
(`docker/docker-compose.yml`, WP-042):

```yaml
device_cgroup_rules:
  - "c 81:* rmw"
```

An access rule for the **device class** instead of a device list. The reasoning there
applies here verbatim: `/dev/ttyUSB0` is not a property of the device but an
order; after a port change a fixed `devices:` entry points into the void, and it must
moreover be fixed **before** the start. For serial adapters it is two further
numbers:

| Major | Devices | Typical hardware |
|---|---|---|
| 188 | `/dev/ttyUSB*` | ESP32 with CP2102 or CH340 |
| 166 | `/dev/ttyACM*` | ESP32-S3/C3 with native USB |

Both rules allow **only** serial devices; other classes remain blocked. The
kernel modules (`cp210x`, `ch341`, `cdc_acm`) are on the host, not in the container;
Debian ships them, but that is to be checked and not assumed.

## Limits, named explicitly

- **The user has to bring the device to the hub.** If the hub is inaccessible, that is
  a trip per node. That is the price, and it is knowingly paid.
- **A node cannot be commissioned without a hub.** Whoever wants to prepare an ESP32 at
  the desk still goes via A.7. The developer path remains.
- **The firmware binary has to be on the installation.** A fresh installation without
  internet cannot set up a node if `install.sh` brings no factory image.
  That is an open question for the delivery, not for this ADR; it is
  noted in WP-166b.
- **Only one device at a time.** If two ESP32s hang on the hub, the user has to choose; the
  interface shows chip type and MAC for that, not the device path.

## Consequences

- **Way 1 remains retrofittable, and cheaply.** The large part of WP-166 is the
  firmware: all identifiers at runtime from NVS instead of from `secrets.h` and
  `node_config.h` (WP-166a), plus a factory image in the release catalog (WP-166b). Both
  are identical for way 1 and way 2. A later browser wizard costs only its
  own frontend part, if HTTPS establishes itself on customer installations anyway.
- **The signing key belongs in the provisioning.** `GM_FIRMWARE_PUBLIC_KEY` is
  today in `node_config.h` and is **different per installation**. A generically built
  binary without this value in NVS would later accept not a single OTA update of this installation;
  the node would be mute after the first update attempt, and it would not look like a
  configuration error.
- **If the premise falls, this point falls with it.** Should nodes one day be
  **delivered pre-flashed**, sold or shipped instead of bought by the customer
  at retail, such a device was never at the customer's hub and cannot have
  been. Then a wireless way into the WLAN is needed, and an access point with a
  form turns from a superfluous detour into a requirement. This decision is then
  to be made anew, not extended. The groundwork (WP-166a: configuration in NVS instead of in
  header files) carries both cases.
- **No access point, no captive portal.** WP-166 named as connection point "the
  provisioning path from WP-160a (access point, portal)"; it does not exist; WP-160a built
  more robust connecting, no portal. It is not needed either: the wire over
  which flashing was done subsequently carries the configuration and the node's
  feedback.
- **The simulation driver is mandatory, not optional** (§49, CLAUDE.md §3a). A
  simulated serial port that behaves like an ESP32 in boot mode keeps the
  process testable without hardware. Via a pseudo-terminal that is considerably
  simpler in the backend than a rebuilt `navigator.serial` in the browser, one more point for
  way 2.
