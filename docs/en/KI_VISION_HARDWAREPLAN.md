# AI vision hardware plan

> **Classification:** The [product concept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md)
> leads on product role, benefit and limits. This plan leads on hardware variants,
> capture, synchronization and the cloud/edge split; it proves no finished implementation.
> The common package mapping stands in the
> product concept.

**As of:** 2026-09-08  
**Status:** Binding planning basis for the further decomposition into work packages  
**Applies together with:** [`PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md), [`CAMERA_EDGE_NODE.md`](CAMERA_EDGE_NODE.md), [`VISION_EDGE_SENSOR_FUSION.md`](VISION_EDGE_SENSOR_FUSION.md)

> **Addendum (2026-09-11): The thermal strand (MLX90640, §2/§5/§12/§13) has been
> removed entirely — WP-247/248/249/250/252/253/273.** The RGB/thermal
> coupling (§12) remained a rough approximation via declared field-of-view angles without
> real optical calibration (WP-248, hardware spike, never built); the added value of the
> key figures stood in no proportion to the permanent complexity (own
> sensor type, own tables, own ingest path). User decision (WP-274). This plan stays as
> historical reasoning, not as the current target state — the RGB chain (§10/§19 step G,
> WP-237) and the `PlantObservation` bracket (§8/§9, WP-245) are unaffected and stay
> in force, only with two instead of three source kinds.

---

## 1. Goal

AutoFlower is to produce a common, temporally consistent plant observation from visible
plant development, spatial leaf temperature and climate.

The core is not "send an image to a language model", but:

```text
Raw data
  ↓
Quality check
  ↓
reproducible key figures
  ↓
Trend
  ↓
Deviation from its own history
  ↓
multivariate classification
  ↓
AI explanation with evidence and uncertainty
  ↓
later check whether the statement was right
```

The plant intelligence stays **observing**. No direct device control path arises from image, thermal or AI results.

---

## 2. Current hardware status

Important for planning and acceptance criteria:

- **Logitech Brio:** present and intended as a high-quality RGB reference camera.
- **Temperature/humidity sensing:** present or part of the existing sensor world.
- **Thermal/infrared camera MLX90640:** **ordered, but currently not yet present and not yet practically tested.**
- An existing NCIR/MLX90614 is **not** the target hardware for the vision product once an MLX90640 is available.

It follows:

> No work package acceptance may presuppose today that the concrete MLX90640 setup has already been practically validated. Field of view, mounting, housing, temperature quality and RGB/thermal registration must be checked empirically after the hardware arrives.

---

## 3. Minimal sensible vision hardware

For the vision core only three kinds of information are considered necessary:

1. **RGB image** — visible development, growth, color, leaf position, visible anomalies.
2. **Thermal image** — spatial plant/leaf temperature.
3. **Air temperature + humidity** — environmental context and VPD.

Additional sensors such as substrate moisture, weight or CO₂ can improve the plant status considerably later, but are **not a prerequisite for the vision architecture**.

A second RGB camera is likewise **optional**, not part of the standard minimum setup.

---

## 4. Thermal replaces the separate IR point measurement

As soon as an MLX90640 array runs reliably, a separate MLX90614/NCIR is no longer considered necessary product hardware.

Reasoning:

- An NCIR essentially delivers an averaged object temperature value over its field of view.
- The MLX90640 delivers a 32 × 24 matrix with 768 temperature points.
- Spatial key figures can be formed from it, for example:
  - `canopy_temp_p50`
  - `canopy_temp_p90`
  - `thermal_spread`
  - `hotspot_area`
  - `leaf_air_delta`
  - `leaf_vpd`
  - `thermal_anomaly_score`

Product decision:

> **MLX90640 is the preferred target hardware. NCIR remains relevant only as a cheaper alternative entry or development path.**

---

## 5. Preferred thermal hardware per variant

### 5.1 Raspberry Pi / High Quality variant

Preferred:

```text
MLX90640-D55
32 × 24
approx. 55° field of view
I²C
```

Reason:

With only 32 × 24 temperature points a narrower field of view is valuable for the plant analysis, because more thermal pixels actually lie on the plant surface.

This improves in particular:

- spatial temperature resolution on the canopy,
- hotspot detection,
- RGB/thermal registration,
- assigning temperatures to individual plant regions.

### 5.2 M5Stack / no-Pi variant

Preferred:

```text
M5Stack Unit Thermal U016
MLX90640
32 × 24
110° × 75°
I²C / Grove
```

This unit is suitable for an M5Stack/ATOM sensor node and needs no additional ESP32 of its own.

The `Thermal2` is less attractive for this use case because it already contains an additional ESP32 itself.

Limitation:

The 110° × 75° field of view is clearly wider than with the D55. The cloud/edge software therefore has to work more with crop, calibration and registration.

---

## 6. Variant A — Raspberry Pi + Logitech Brio + thermal

### Hardware

```text
Logitech Brio 4K
      │ USB
      ▼
Raspberry Pi 4 or newer
      ▲
      │ I²C
MLX90640-D55

Temperature/RH
      │
      └── assigned in time to the same observation
```

### Role of the Raspberry Pi

The Pi here is **not a local hub for AutoFlower**, but an optional vision/camera edge node.

Its tasks:

1. Detect the Brio stably.
2. Set exposure, focus and white balance reproducibly.
3. Produce RGB captures on a schedule.
4. Read out the thermal matrix.
5. Merge captures in time.
6. Perform the quality check.
7. Buffer data locally during network outage.
8. Send RGB, thermal and metadata to the cloud.

Later optionally:

- plant segmentation locally,
- RGB/thermal registration locally,
- simple reproducible key figures locally.

The long-term plant intelligence, grow history, user feedback and forecast evaluation stay central platform functions.

### Advantage

- best RGB image quality,
- very controllable camera settings,
- good synchronization,
- RGB and thermal can be mechanically fixed together,
- local preprocessing possible.

### Disadvantage

- additional Linux device at the customer,
- power supply, OS, updates, storage and installation,
- higher hardware and support complexity.

This variant is therefore **High Quality / Advanced Vision**, not necessarily the cloud standard.

---

## 7. Variant B — pure cloud variant without a Raspberry Pi

The cloud variant is to follow the original motherplant.io principle:

> Small internet-capable nodes at the customer, central intelligence in the cloud.

### RGB camera

Preferred M5Stack camera:

```text
M5Stack Unit CamS3-5MP
ESP32-S3
5 MP
Wi-Fi
```

Important:

> The CamS3-5MP is not a passive camera module that has to be connected to an ATOM. It is itself a complete ESP32-S3 camera node and is to send its JPEG directly via HTTPS to AutoFlower.

Alternative compact single-device solution:

```text
M5Stack AtomS3R-M12
ESP32-S3
3 MP OV3660
Wi-Fi
Grove
```

For pure image quality the CamS3-5MP remains the preferred M5Stack reference.

### Thermal + climate

Separate small sensor node:

```text
ATOM Lite / AtomS3
      │
      ├── M5Stack Unit Thermal U016 / MLX90640
      └── ENV-IV / SHT40 temperature + RH
```

If several Grove I²C devices are operated on the same ATOM, a Grove/unit hub can be used, provided addresses and electrical constraints fit.

### Data flow

```text
CamS3-5MP ───────────────┐
JPEG + timestamp         │
                         │
ATOM + thermal ──────────┤
32×24 matrix             │
                         ├── Internet ──▶ motherplant cloud
ATOM + temp/RH ──────────┤                  │
measurements             │                  ▼
                         │           Plant Observation
                         └──────────────▶ Sensor fusion
```

No Raspberry Pi is necessary.

---

## 8. Hardware-independent common contract

Both variants must produce the same logical observation. `PlantObservation` is
a temporally assigned compilation of typed sources from PI-01/WP-239,
not a new common table for raw measurements and key figures. Each source keeps
reference, its own capture time, unit, origin, version and quality reason.
The following schema is a domain sketch; the complete contract is defined in WP-239.
Missing sources remain permissible and visible.

```text
PlantObservation
  observation_id
  grow_id
  zone_id
  captured_at

  sources:
    canopy_rgb
    canopy_thermal
    climate

  visual_metrics:
    canopy_cover
    growth_rate
    green_index
    leaf_angle

  thermal_metrics:
    canopy_temp_p50
    canopy_temp_p90
    thermal_spread
    hotspot_area
    leaf_air_delta
    leaf_vpd

  quality:
    rgb_quality
    thermal_quality
    registration_quality
```

Whether the data arrive via:

```text
Brio -> Raspberry Pi -> cloud
```

or:

```text
CamS3 -> cloud
ATOM thermal -> cloud
ATOM climate -> cloud
```

must play no role for the downstream plant intelligence.

The Raspberry Pi is thus **an optional execution variant**, no architecture prerequisite.

---

## 9. Synchronization

### Raspberry Pi variant

The Pi can capture RGB and thermal directly in a common capture cycle.

Example:

```text
10:00:00 RGB
10:00:01 Thermal
10:00:02 Climate
```

### No-Pi cloud variant

Several nodes synchronize their clock and deliver exact timestamps.

Example:

```text
09:59:58 Climate
10:00:01 Thermal
10:00:03 RGB
```

The cloud assigns them within a defined time window to the same `PlantObservation`.

Missing sources stay visible:

```text
RGB      OK
Thermal  OK
Climate  MISSING
```

No values are invented or silently replaced.

---

## 10. RGB evaluation

The RGB camera is treated as a sensor in substance.

First target key figures:

- `canopy_cover`
- `growth_rate`
- `green_index`
- `color_uniformity`
- `leaf_angle`
- later `anomaly_score`

The trend is more important than a universal absolute value.

Example:

Not:

> Green index 0.68 is bad.

But:

> Green index fell from 0.74 to 0.68 within four days.

---

## 11. Thermal evaluation

Thermal is not treated primarily as a visible "thermal image feature" but as a measurement channel.

Target key figures:

- `canopy_temp_p50`
- `canopy_temp_p90`
- `thermal_spread`
- `hotspot_area`
- `leaf_air_delta`
- `leaf_vpd`
- `thermal_anomaly_score`

Absolute thermal values are always evaluated with source, quality and a temporally matching air state.

---

## 12. RGB/thermal fusion

Target pipeline:

```text
RGB
 │
 ▼
Plant segmentation
 │
 ▼
Plant mask
 │
 ├─────────────┐
 │             │
 │          Thermal
 │             │
 └──────┬──────┘
        ▼
Temperature only on the detected plant surface
```

This is to prevent pot, tent wall, poles and substrate from unnoticeably distorting the plant/leaf temperature.

With the D55 variant this coupling is geometrically simpler. With the M5Stack U016 the wider field of view must be taken into account in the calibration.

---

## 13. Housing and mounting plan for thermal

### 13.1 Current state

The thermal hardware is **not yet present**. Therefore **no final housing is currently determined or bought**.

The first real hardware test takes place initially open or with a simple provisional mount.

### 13.2 Why a housing makes sense later

For continuous operation in the grow tent the following are to be protected:

- circuit board,
- solder joints,
- connectors,
- cable strain,
- electronics against dust and high humidity,
- electronics against unintended touching or bumping.

### 13.3 IR optics must not sit behind ordinary transparent material

The sensor opening must not simply be placed behind ordinary glass, acrylic or any transparent plastic.

The housing should therefore either:

- leave the thermal optics open,
- or later use only a window expressly suitable for the relevant long-wave IR range.

For the prototype the following applies:

> **Sensor optics free, electronics protected.**

A short mechanical shield must not cut off the defined field of view.

### 13.4 Test order after arrival

1. Put the module into electrical operation.
2. Read out the raw matrix and check plausibility.
3. Measure the practical field of view in the real tent.
4. Determine a sensible distance to the plant.
5. Check how much plant surface versus background is captured.
6. Plausibilize the temperature distribution with the air temperature.
7. Test RGB/thermal alignment with the reference camera.
8. Only then dimension the final mount and housing.

### 13.5 Goal for the Raspberry Pi / Brio variant

In the long term a common mechanical camera head is preferred:

```text
┌─────────────────────────────────┐
│      motherplant Vision Head     │
│                                 │
│   [ RGB / Brio ]   [ Thermal ]  │
│                        ◉        │
└─────────────────────────────────┘
             │
           Mount
```

Goal:

- defined distance between RGB and thermal,
- defined angle,
- reproducible mounting,
- simpler RGB/thermal registration,
- the customer aims only one common head at the plant.

In the long term the housing is thus not only protection but part of the **calibration geometry**.

---

## 14. Second RGB camera

A second RGB camera is not part of the standard minimum setup.

Priority:

```text
1. one good RGB camera
2. Thermal
3. clean RGB/thermal fusion
4. only afterwards validate the benefit of a second RGB perspective
```

A later `under_canopy_rgb` can supplement lower canopy, stem and substrate surface, but may only be introduced if a real additional product benefit against cost and installation effort has been proven.

---

## 15. Quality check before AI

Before every comparative analysis there are technical quality gates.

RGB at least:

- brightness plausible,
- no strong over-/underexposure,
- sufficient sharpness,
- camera not covered,
- perspective still comparable.

Thermal at least:

- complete plausible 32×24 matrix,
- sufficient valid pixels,
- technically plausible value range,
- sensor responds within the capture window,
- registration quality sufficient if RGB/thermal fusion is used.

With a moved camera, comparative image key figures are paused instead of producing false growth values.

---

## 16. Plant intelligence

The central evaluation connects:

```text
RGB history
   +
Thermal history
   +
Air temperature / RH / VPD
   +
Grow phase and history
   ↓
State
   ↓
Trend
   ↓
Deviation
   ↓
multivariate finding
   ↓
AI explanation with evidence and uncertainty
```

Example:

> For three observations a part of the right canopy has been thermally warmer than in the personal comparison range. At the same time the leaf position has changed. Air temperature and humidity lay in the previous range. A cause is not proven by this; first check water availability, light distance and measurement position.

No unsubstantiated disease diagnosis and no direct device intervention.

---

## 17. Personal baseline

The primary reference is the concrete grow, not a universal limit.

The system learns, for example:

- typical leaf temperature at comparable climate,
- typical temperature difference leaf to air,
- normal growth rate per phase,
- normal leaf position per time of day,
- normal thermal distribution within the canopy.

This makes it possible to recognize "unusual for this plant/this grow" early, before a diagnosis is attempted.

---

## 18. Feedback and self-check

Relevant notices are later to be confirmable or dismissible.

This makes the following measurable:

- confirmation rate,
- false alarms,
- lead time,
- forecast quality,
- benefit per finding type.

In the long term the platform is to be able to evaluate its own verifiable statements.

---

## 19. Recommended work package order

A–N name technical sub-steps, not a second series of standalone work packages.
The mapping to PI and WP
is the common planning overview. The order is not a rigid dependency chain:
The hardware test E can start in parallel after arrival. Plant-related thermal values H
presuppose a validated plant assignment; for RGB masks, I is required for that.
Unmasked matrix statistics may only be called scene temperatures.

### A — Hardware-independent observation contract

Model RGB, thermal, climate, time, grow, zone, source and quality together.

### B — Cloud observation synchronization

Merge independent nodes by time window or observation ID.

### C — RGB source path

Bring Brio/Pi and CamS3 as two source variants onto the same cloud contract.

### D — Thermal source path

Transport, store and quality-check the MLX90640 raw matrix.

### E — Hardware spike after the ordered thermal module arrives

Validate practically:

- driver,
- field of view,
- mounting distance,
- measurement stability,
- drift/noise,
- required sampling/averaging logic,
- housing requirements,
- RGB/thermal alignment.

### F — RGB quality gate

Detect sharpness, exposure, occlusion and camera displacement.

### G — first RGB key figures

`canopy_cover` and `growth_rate` first, then color and leaf position.

### H — first thermal key figures

`canopy_temp_p50`, `canopy_temp_p90`, `thermal_spread`, `hotspot_area`.

### I — RGB/thermal registration

Couple the plant mask from RGB with thermal.

### J — Leaf/climate key figures

`leaf_air_delta` and `leaf_vpd` from a temporally matching plant observation.

### K — personal baseline

Own history by phase and time of day as the primary comparison basis.

### L — multivariate findings

Evaluate RGB, thermal and climate together.

### M — plant status interface

Prioritized statements with evidence instead of separate unconnected sensor displays.

### N — user feedback and self-check

Confirm/dismiss notices and measure forecast quality.

---

## 20. Architecture guiding principle

> **The plant intelligence is hardware-independent. Raspberry Pi and pure M5Stack cloud nodes are two equivalent ways to deliver the same qualified plant observations.**

The Raspberry Pi must not become a compulsion for the cloud version.

The hardware effort at the customer is only to grow if an additional sensor demonstrably delivers new information.


## 21. Image details for WP-237

The valid details of the removed camera concept are continued here:

- Reproducible exposure, white balance and focus; quality check before every analysis.
- A reference card with color/gray patches and a known distance is the recommendation for
  color and scale reference. The decision and the setup step belong before
  implementation in WP-236/237; without a suitable reference no reliable color or length values.
- Temporal image registration using immovable references. With insufficient quality
  comparison key figures are suspended with a reason, not issued as growth.
- First `canopy_cover` (%) and `growth_rate` (%/day), per zone and perspective, with
  input images, calculation version and quality status as origin. The exact
  rate definition must be fixed before implementation; percentage points and relative
  percentage change must not be mixed.
- Stagnation of image area alone proves no problem: take phase, occlusion, canopy closure
  and capture quality into account. Further color/shape key figures follow only after
  validation; a top view promises no assessment of leaf undersides or macro features.
- Lead anomalies with location, start, course and end; repeated observations
  of the same state must not create new messages uncontrollably.
- Notices refer to image section, time series and zone values. Confirmation or
  rejection evaluates their benefit, but yields no secured disease diagnosis.
- For WP-237 provide a fixed comparison image series or simulation.
  Model text explains observations; it replaces no reproducible key figure.

Product limits, forecast evaluation and success criteria stand in the
[product concept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md), concrete acceptance and status in the
product concept.
