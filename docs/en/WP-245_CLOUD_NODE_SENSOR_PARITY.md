# WP-245 — Bring the cloud node assistant to sensor parity

**Status:** TODO  
**Dependencies:** WP-186b / ADR-0026, WP-160, WP-166c, WP-175, WP-220

## Starting point

The firmware already supports several sensor types and their runtime configuration. In particular, capacitive substrate moisture is fully implemented: pin, activation, raw-value measurement and the individual two-point calibration via `sensor.soil.raw_dry` and `sensor.soil.raw_wet` are in place.

The local hub assistant already reflects this state better. There, substrate moisture can be selected when setting up a node. After setup, the sensor can be calibrated directly through the interface: once in air and once in water. For this the interface reads several serial raw values, forms an average and writes the two calibration points to the node.

The cloud assistant at `frontend/app/setup/node/page.tsx`, by contrast, is currently limited to exactly one climate sensor. The field `Sensor am Board` offers only:

- SHT3x / M5Stack ENV II/III,
- DHT22,
- no sensor.

Substrate moisture and the load cell/HX711, which the firmware and the local assistant already support, do not appear there. This gives the user the wrong impression that these sensors are technically not supported in cloud mode.

In addition, today's dropdown is conceptually too narrow: a node can take on different measuring tasks at the same time, for example climate **and** substrate moisture. An exclusive choice `Sensor am Board` therefore does not fully represent the hardware model. Only DHT22 and SHT3x must remain mutually exclusive, because both deliver the same measured quantities.

## Goal

For the supported ESP32 sensors, the cloud setup path should offer the same range of functions as the local setup path.

A user of the cloud interface must not need to know which `SET sensor.*` keys the firmware has. They select the sensors that are actually connected, specify the connections if needed, and for sensors that require calibration are guided straight through it.

## Scope

### 1. Do not model sensor selection as a single choice

Today's dropdown `Sensor am Board` is replaced by a fitting selection.

At least these are supported:

- temperature + humidity via SHT3x / M5Stack ENV II/III,
- temperature + humidity via DHT22,
- substrate moisture via capacitive analog sensor,
- weight via load cell + HX711,
- no sensor.

SHT3x and DHT22 stay mutually exclusive. All functionally independent sensors may be activated at the same time, for example:

- SHT3x + substrate moisture,
- DHT22 + substrate moisture,
- SHT3x + substrate moisture + scale.

### 2. Cover pin configuration completely

The cloud interface writes the same runtime fields the firmware already understands.

For substrate moisture at least:

- `sensor.soil.pin`
- `sensor.soil.enabled`

The firmware rule still applies: analog sensors must be on ADC1, i.e. GPIO 32–39. The interface should offer only valid connections, or reject invalid input in an understandable way before writing.

For the scale at least:

- `sensor.weight.dout`
- `sensor.weight.sck`
- `sensor.weight.enabled`

The existing firmware checks remain the last authority. The interface should, however, prevent the same obvious errors before writing wherever possible.

### 3. Calibrate substrate moisture directly in the cloud flow

After flashing and setup, the serial Web Serial connection stays usable for a calibration step.

The interface guides through two measurements:

1. **In air**
   - Hold the sensor dry and free.
   - Read several lines `Substratfeuchte: Rohwert <n>`.
   - Form the average.
   - Write it as `sensor.soil.raw_dry`.

2. **In water**
   - Immerse only the intended sensor area up to the marking.
   - Again read several raw values and average them.
   - Write it as `sensor.soil.raw_wet`.

Then both values are saved. The user should not have to copy down ADC numbers or operate a console.

The existing local implementation in `frontend/app/knoten/NodeAssistent.tsx` is the reference for this and is not to be reinvented as a second, diverging logic. Shared calibration logic should be moved into a reusable component/function where possible.

### 4. Align scale calibration as well

If the load cell is offered in the cloud assistant, its existing calibration must be reachable too:

- tare when empty,
- enter a known weight,
- capture the raw value with the weight,
- save the calibration values.

Here too the local assistant is the reference.

### 5. Make the final state unambiguous

After setup, the cloud assistant shows for each selected sensor at least one of these states:

- set up and delivering values,
- set up, but still to be calibrated,
- no raw values received / check connection,
- invalid configuration rejected by the firmware.

A node must not appear fully set up if an activated sensor cannot yet publish functional measured values because a mandatory calibration is missing.

## UX requirement

The interface describes the hardware from the user's point of view, not via firmware keys.

Example for substrate moisture:

1. Activate `Substratfeuchte`.
2. Select the connection.
3. Flash and set up the board.
4. `Sensor kalibrieren`.
5. `An der Luft messen`.
6. `Im Wasser messen`.
7. Confirmation: `Kalibrierung gespeichert` and the current percentage value, as soon as available.

No manual entry of `raw_dry`, `raw_wet` or serial commands in the normal product path.

## Technical guardrails

- The firmware remains the source of truth for permissible configurations.
- No fixed universal dry/wet values: calibration belongs to the individual sensor.
- An uncalibrated substrate moisture sensor still does not publish an invented percentage value.
- Raw values may be visible for diagnosis and calibration, but are not a normal measured value of the product interface.
- The cloud path uses the existing Web Serial transport; no additional transport path just for calibration.
- Local and cloud assistants should use the same UI/protocol building blocks for sensor configuration and calibration wherever possible, so the two modes do not drift apart again.

## Acceptance criteria

1. In the cloud interface, a new node with substrate moisture can be set up without a console or manual `SET` commands.
2. Climate and substrate moisture can be activated on the same node at the same time.
3. SHT3x and DHT22 cannot be activated at the same time.
4. For substrate moisture only ADC1 pins are permitted, or rejected with an understandable message.
5. After flashing, `An der Luft` can be measured and saved as `sensor.soil.raw_dry`.
6. After that, `Im Wasser` can be measured and saved as `sensor.soil.raw_wet`.
7. For both calibration points, not just a single value but an average of several serial raw values is used.
8. After complete calibration, the node publishes `substrate_moisture` in percent; without complete calibration it still does not.
9. A load cell/HX711 can be selected in the cloud assistant and calibrated via the existing two-point calibration.
10. The local hub assistant keeps its existing capabilities.
11. Shared sensor/calibration logic is not duplicated as two independent implementations.
12. Automated frontend tests cover at least multi-sensor selection, DHT22/SHT3x exclusion, substrate moisture configuration values and the adoption of both calibration points.

## Not part of this work package

- developing new sensor types in the firmware,
- automatic functional determination of an optimal irrigation time,
- changing the percentage formula for substrate moisture,
- wireless recalibration of a node that has already been removed, without serial access,
- hardware detection by automatic electrical identification of connected sensors.

## Relevant existing implementation

- `firmware/esp32/core/soil_moisture.h`
- `firmware/esp32/core/node_config.cpp`
- `firmware/esp32/src/main.cpp`
- `frontend/app/knoten/NodeAssistent.tsx`
- `frontend/app/setup/node/page.tsx`
- `frontend/lib/nodeSetup.ts`
- `frontend/lib/webserial.ts`

## Background of the finding

The finding arose during real cloud onboarding: under `Neuen Knoten hinzufügen`, the field `Sensor am Board` shows only temperature/humidity, although the same firmware version already supports substrate moisture and the local assistant offers this capability. This work package therefore does not close a firmware gap, but a product and interface gap between the two setup paths.
