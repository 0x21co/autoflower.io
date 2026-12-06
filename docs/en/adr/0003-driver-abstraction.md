# ADR-0003 — Devices exclusively through drivers

**Date:** 2026-08-26 · **Status:** accepted · **Spec:** §8, §9, §10

## Context
The system must not depend on one manufacturer. To be supported are, among others,
ESP32, MQTT, ESPHome, Modbus, Zigbee, Z-Wave, Shelly, Tasmota, 0–10 V, PWM, relays.

## Decision
Every device is addressed through a `DeviceDriver` protocol
(`connect`, `getState`, `setState`, `getCapabilities`, `healthCheck`).
Capabilities are declared through a `DeviceCapabilities` object, not through
type checks in the code. **Device-specific code lives exclusively in `drivers/`.**
Drivers can be added as plugins without changing the core.

## Consequences
Automation logic knows only capabilities and limits. A new manufacturer is a
new driver, not a change to the rule engine, safety or AI. The price is a
layer of indirection and the discipline to declare capabilities honestly.
