# ADR-0014 — Firmware toolchain and native testability

**Date:** 2026-08-28 · **Status:** accepted · **Spec:** §6, §36, §37, §49

## Context

WP-027 demands firmware for the ESP32 grow node: sensor publish, relay/PWM/0–10 V output,
watchdog and a local fallback profile if the hub has not been heard from for more than 60 seconds
(§37). So far `firmware/esp32/` contains only a `.gitkeep`.

Spec §49 demands simulation mode: the platform must stay developable without physical hardware
and **automatically testable**. For the backend that means a simulator and pytest against
a `FrozenClock`. For firmware there is no equivalent: a `pytest` that needs an ESP32
would be no test but a field trial.

## Decision

**PlatformIO** as the build system, **C++17**, the **Arduino framework** as the target for the ESP32
(the libraries for WiFi, MQTT over TLS and the usual sensors are mature and
documented there; ESP-IDF directly would offer no advantage that outweighs the additional complexity).

**The core logic is strictly separated from the hardware binding**, the same separation as
`DeviceDriver` in the backend (ADR-0003), only on the firmware side:

```
firmware/esp32/
├── core/       pure C++, no Arduino.h, no WiFi, no MQTT client.
│               Fail-safe state machine, fallback profile, local light schedule,
│               payload codec. Time comes in as a parameter (uint32_t seconds), never from
│               a clock of its own, exactly the principle of backend/core/clock.py.
├── src/        main.cpp and HAL: WiFi, PubSubClient/TLS, GPIO/PWM/0–10 V, sensors.
│               Wires core/ to real hardware. Not natively testable, only
│               compilable (PlatformIO `esp32dev` target, no target hardware needed
│               for a build).
├── test/native/ Tests for core/, compiled with the host compiler (PlatformIO env
│               `native`), run without an ESP32 in seconds.
└── platformio.ini
```

**No external test framework.** A minimal, self-written set of assert macros
(`test/native/test_framework.h`) suffices for a handful of state tests and does not make the
firmware toolchain depend on yet another third-party dependency whose version
would have to be maintained. Unity (the usual PlatformIO test framework) brings no advantage
that justifies this additional dependency as long as the test set stays small; if it grows,
switching with the same test cases is possible at any time.

**The native test runs in the container** (ADR-0006): `scripts/check.sh` builds a
dedicated, slim image from `firmware/esp32/Dockerfile.native` (base `gcc:13`) for it, so that
no second, unpinned image (`docker run gcc:13` directly) makes the check unreproducible.

## Rationale

**The honest proof without target hardware is the fail-safe state machine, not the
complete node.** Watchdog timeout and fallback profile are exactly the logic that counts
in an emergency (§36/§37), and exactly the logic that can be checked completely without WiFi, MQTT or
real GPIOs: a sequence of timestamps in, a state out. The
HAL binding (connecting WiFi, the MQTT TLS handshake, actually switching a relay) cannot
be simulated honestly; a mock WiFi would be a claim about real behavior
that nobody measures. For it, the proof stays limited to **compilability** until
F-004 (target hardware) is answered.

**That is why WP-027 is split:**

- **WP-027a:** fail-safe core logic, native tests, no hardware library included.
- **WP-027b:** HAL binding: MQTT payload per `docs/MQTT.md`, TLS with the root CA from
  `scripts/certs.sh` (WP-038c1), node token, GPIO/PWM/0–10 V drivers, sensor drivers.
  Proof via a PlatformIO build without target hardware; operation on a real node stays
  open until F-004 is answered.

## Limits, named explicitly

- The native test does **not** check timer accuracy, WiFi reconnect behavior,
  a real MQTT TLS connection or the current draw of a relay. It checks that the
  state machine, given timestamps, does what §36/§37 demand.
- The PlatformIO build for `esp32dev` does not run automatically in `scripts/check.sh`; it
  needs the ESP32 toolchain (several hundred MB) and without target hardware brings no
  additional proof beyond the native test. It is to be triggered manually
  (`docs/DEVELOPMENT.md`) and becomes mandatory as soon as F-004 names target hardware.
- A hardware watchdog (`esp_task_wdt`) protects against a hanging task, not against the
  loss of the hub connection; in the spec's vocabulary both are called "watchdog" but are
  two different mechanisms. The hardware watchdog belongs to WP-027b and is by nature
  not natively testable: its only purpose is to end a real hang on real hardware.

## Consequences

- Whoever extends `core/` first writes a native test; the rule from §74 applies to
  firmware too.
- `src/` may use `core/` only, never the other way round. A `#include <Arduino.h>` in `core/`
  would break this boundary.
