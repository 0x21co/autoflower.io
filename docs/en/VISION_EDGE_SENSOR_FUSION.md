# Vision Edge sensor fusion — several cameras, thermal and one shared plant state

**As of:** 2026-09-08  
**Status:** Binding extension of the camera / plant intelligence concept  
**Applies together with:** [`CAMERA_EDGE_NODE.md`](CAMERA_EDGE_NODE.md), [`PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md)

> **Addendum (2026-09-11): the thermal part of this plan has been rolled back**
> — same reasoning as in the addendum to
> `KI_VISION_HARDWAREPLAN.md`: without a real optical calibration, the RGB/thermal
> coupling remained too imprecise an approximation. The multi-RGB-camera parts
> of this plan are unaffected and remain an ambition, not the current state.

---

## 1. The decision in one sentence

In the long term, the Raspberry Pi camera edge node is not regarded merely as an image uploader,
but as a **Vision Edge Node** that synchronizes several visual sensors, checks their quality
locally and produces from them a shared, temporally consistent plant observation.

The target picture supports in particular:

- a main RGB camera above the canopy,
- optionally a second RGB camera below the canopy,
- optionally a thermal array for spatial leaf temperature,
- later further camera roles such as side view or macro,
- fusion of these visual sources with AutoFlower's normal measured values.

The edge node remains **observing**. It does not switch devices and does not change
setpoints.

---

## 2. Why this extension is needed

The previous camera edge concept deliberately starts small:

```text
USB camera -> Raspberry Pi -> JPEG -> cloud
```

That is right as an MVP, but not enough as a target architecture for plant intelligence.

A single capture answers only part of the relevant questions:

- The top view sees plant area, growth and distribution in the canopy.
- A perspective under the leaf canopy sees lower leaves, stem and substrate surface.
- A thermal sensor sees temperature distribution, but hardly any visual detail.
- Substrate moisture, air values and weight come from other sensors.

The product value therefore does not arise from a single camera, but from the
**temporally and spatially merged evidence**.

The unit plant intelligence works with should in the long term no longer be
`an image`, but a **plant observation**.

---

## 3. Hardware decision: NCIR and thermal have different roles

### 3.1 NCIR / MLX90614 remains a sensible entry point

The existing M5Stack NCIR with MLX90614 remains sensible for the first stage of
infrared leaf temperature.

It is suited for:

- building the whole data path for leaf temperature,
- first time series of leaf-air difference,
- first plant-related VPD calculations,
- tests of quality, zone, calibration and plant status,
- a cheap minimal hardware configuration.

The conceptual classification is important: the sensor delivers **one averaged
object temperature value over its field of view**. It is therefore not a spatially pinpoint
camera and, at greater distance, can capture leaf, background or other objects at the same time.

The data model should explicitly treat this measurement channel as a point/area measurement,
not as a thermal image.

Proposed source class:

```text
ir_point
```

### 3.2 MLX90640 becomes the preferred target path

For the more advanced plant intelligence, a thermal array such as MLX90640 is preferred.

An MLX90640 delivers a matrix of 32 x 24 temperature points. That is not a high-resolution
photo camera, but enough to capture spatial temperature distributions in the canopy.

Proposed source class:

```text
thermal_frame
```

The decisive added value over a single value is not image aesthetics, but
the spatial statistics:

- typical leaf temperature instead of just one measuring point,
- warm and cold partial areas,
- temperature spread within the canopy,
- hotspot area,
- differences between plants or sub-zones,
- development of this distribution over time.

### 3.3 Product decision

For product planning this means:

> **NCIR is the sensible entry-level and MVP hardware. Thermal is the preferred
> target hardware for the spatial plant response.**

NCIR is not fundamentally invalidated by thermal. Both sources may exist in parallel or
as alternatives.

---

## 4. RGB + thermal: the actual sensor fusion

A thermal array alone does not reliably know which temperature points are actually leaf.
The field of view may also contain pot, tent wall, frame, substrate or background.

The Vision Edge Node should therefore, where possible, register RGB and thermal geometrically
to each other.

Target pipeline:

```text
RGB capture
   |
   +--> plant/leaf segmentation
   |          |
   |          v
   |      plant mask
   |          |
Thermal ------+
   |
   v
only temperature values on detected plant area
```

This yields not just temperature values in the camera image but qualified
**plant temperature metrics**.

Proposed metrics:

| Metric | Meaning |
|---|---|
| `canopy_temp_p50` | Median of the temperature on the detected plant area |
| `canopy_temp_p90` | Temperature limit of the warmest 10 % of the plant area |
| `canopy_temp_p10` | Temperature limit of the coldest 10 % |
| `thermal_spread` | Spatial temperature spread in the canopy |
| `hotspot_area` | Share of unusually warm plant area |
| `coldspot_area` | Share of unusually cold plant area |
| `leaf_air_delta` | Leaf temperature minus air temperature |
| `leaf_vpd` | Plant-related VPD derived from leaf and air state |
| `thermal_anomaly_score` | Deviation from the personal spatial thermal normal image |

All metrics carry time, zone, source, quality and, where applicable, plant reference.

---

## 5. Two RGB cameras make sense — but with clear roles

A second camera is not introduced simply to have more images. It gets a
different **observation role**.

### 5.1 `canopy_rgb`

Typical position: above or obliquely above the canopy.

Suited for:

- `canopy_cover`,
- growth rate,
- distribution of the canopy,
- colour and homogeneity metrics,
- large visible abnormalities,
- assignment to thermal areas,
- a temporally stable reference capture.

### 5.2 `under_canopy_rgb`

Typical position: below or to the side under the leaf canopy.

Suited for:

- lower leaves,
- stem and branching,
- dead plant material,
- visible changes in the lower canopy,
- leaf undersides, as far as viewing angle and resolution allow,
- pot and substrate surface,
- condensation, algae, deposits or other visible changes,
- context for irrigation or maintenance events.

This role is deliberately **not called `root_camera`**.

A normal RGB camera does not see roots in the substrate. The actual root zone continues to be
described in AutoFlower by measurement channels such as substrate moisture, optionally pot weight and
further future root-zone sensors.

### 5.3 Later roles

The model must be extensible without an architecture change:

```text
canopy_rgb
under_canopy_rgb
side_rgb
macro_bud
canopy_thermal
```

A camera has one role. A role determines which metrics and statements are technically
permissible.

Example: an `under_canopy_rgb` must not alone deliver a statement on the overall
canopy closure. A `canopy_rgb` must not claim to have checked the leaf undersides.

---

## 6. The Raspberry Pi becomes a Vision Edge Node

The existing `Camera Edge Node` remains the right MVP starting point. The target picture is
extended, however.

```text
                 RASPBERRY PI / VISION EDGE NODE

      +----------------+----------------+----------------+
      |                |                |                |
      v                v                v                v
 canopy_rgb      under_canopy_rgb  canopy_thermal   later further
 4K/UVC          UVC/CSI            MLX90640         roles
      |                |                |
      +----------------+----------------+
                       |
                       v
                Capture coordination
                       |
                       v
                  Quality gates
                       |
                       v
              Registration / fusion
                       |
                       v
              Edge metrics / metadata
                       |
                       v
                Observation bundle
                       |
                       v
                 AutoFlower
```

### 6.1 What remains an edge task

- hardware detection,
- stable camera identification,
- time-coordinated capture,
- constant camera settings,
- quality check,
- local buffering,
- upload and retry,
- simple reproducible image/thermal metrics, as far as sensible on the target hardware.

### 6.2 What does not automatically become an edge task

- full plant intelligence,
- long-term grow history,
- complex multivariate interpretation,
- user feedback and forecast evaluation,
- device control.

The architecture may compute metrics both locally and centrally. The
technical definition of a metric stays identical, regardless of where it runs.

---

## 7. Synchronized capture instead of random single images

For sensor fusion, the sources must have a shared observation time.

A plant observation therefore gets a planned time window, for example:

```text
10:00:00 canopy_rgb
10:00:02 under_canopy_rgb
10:00:03 thermal_frame
```

These three captures belong technically to the same observation, provided the maximum
time deviation is respected.

If a source is missing, the observation is not invented. It is marked as incomplete:

```text
canopy_rgb:       OK
under_canopy_rgb: MISSING
thermal_frame:    OK
```

Plant intelligence may then use only statements whose necessary
evidence is actually present.

---

## 8. Observation bundle as the shared unit

Proposed logical model:

```text
PlantObservation
  observation_id
  grow_id
  zone_id
  captured_at
  quality

  sources:
    canopy_rgb
    under_canopy_rgb
    canopy_thermal

  visual_metrics:
    canopy_cover
    growth_rate
    green_index
    leaf_angle
    necrosis_area

  thermal_metrics:
    canopy_temp_p50
    canopy_temp_p90
    thermal_spread
    hotspot_area
    leaf_air_delta
    leaf_vpd

  context_refs:
    air_temperature
    humidity
    vpd
    substrate_moisture
    pot_weight
    co2
    grow_phase
```

The bundle need not necessarily physically copy the raw images into a shared object.
It can consist of stable references to existing media and measurement records.

What is decisive is the **technical belonging together**.

---

## 9. Connection with the existing plant intelligence

The plant observation is not a parallel AI system. It is fed into the existing
shared observation contract.

Target picture:

```text
Vision Edge observation
          +
ESP32/M5 sensor values
          +
Grow context
          |
          v
Shared observation contract
          |
          v
State -> trend -> deviation -> forecast
          |
          v
Hint with evidence and uncertainty
```

A plant status can then, for example, say with justification:

> For three observations, a small part of the right canopy has been thermally warmer than
> the personal comparison range. The middle plant area continues to grow normally,
> in the lower canopy no parallel visible change can be seen. Air VPD and
> substrate moisture were within the previous range.

The statement remains observing. It claims no cause that is not evidenced.

---

## 10. Visual context events

Several cameras can additionally provide context that prevents normal
human interventions from being interpreted as a plant anomaly.

Possible later events:

- camera moved,
- perspective changed,
- tent opened,
- person in the image,
- plant strongly moved or rearranged,
- pot moved,
- probable manual watering,
- maintenance on the grow.

These events are initially **context**, not actuation.

Example:

```text
08:42 Person / maintenance detected
08:44 Pot weight +1.7 kg
08:45 Substrate moisture rises significantly
```

From this the system may derive a hint such as `probable watering during manual
work`, with corresponding uncertainty.

It must not claim that a particular pump switched.

---

## 11. Camera continuity becomes mandatory

As soon as images become measured values, a changed perspective is a sensor fault.

The Vision Edge Node must therefore be able, in the long term, to detect:

- camera shifted,
- camera rotated,
- zoom/focus strongly changed,
- reference area no longer visible,
- image no longer registrable with the previous series.

When a quality threshold is exceeded, comparative image metrics are paused.

Product state:

> Kamera wurde vermutlich bewegt. Wachstumsvergleich pausiert, bis die Position bestätigt
> oder eine neue Referenz übernommen wurde.
>
> *(English: The camera was probably moved. Growth comparison is paused until the position
> has been confirmed or a new reference has been adopted.)*

This prevents spuriously precise growth or area changes that arose only from a
changed perspective.

---

## 12. Plant identity as a later extension

For several plants within the same camera perspective, `zone_id` is not always
enough in the long term.

Optional target model:

```text
plant_id
```

A plant observation can then contain metrics both for the whole zone and for
individual plants.

Example:

```text
Zone canopy:      growth_rate 3.1 %/day
Plant A:          growth_rate 4.0 %/day
Plant B:          growth_rate 3.6 %/day
Plant C:          growth_rate 0.8 %/day
```

Precisely the lagging of a single plant can show up earlier than a
change in the overall canopy.

This function is not a prerequisite for the first Vision Edge build-out.

---

## 13. Hardware target picture

### Minimal configuration

```text
Raspberry Pi + canopy_rgb
```

Benefit:

- images,
- time-lapse,
- plant area,
- growth rate,
- image anomalies.

### Extended configuration

```text
Raspberry Pi
  + canopy_rgb
  + MLX90640
```

Additionally:

- spatial leaf temperature,
- thermal distribution,
- leaf-air difference,
- plant-related VPD.

### Recommended target picture

```text
Raspberry Pi
  + canopy_rgb (high-quality 4K UVC camera, e.g. BRIO)
  + under_canopy_rgb
  + canopy_thermal (MLX90640)
```

Optionally, normal ESP32/M5 sensor nodes remain in addition for climate, substrate,
CO2 and other measured quantities.

---

## 14. Prefer thermal directly on the Pi

If the Raspberry Pi is the sensor-fusion node anyway, a thermal array should
where possible be read directly by it.

This avoids unnecessary intermediate components and makes easier:

- shared timestamps,
- deterministic capture,
- access to the raw temperature matrix,
- RGB/thermal registration,
- uniform quality assessment.

A thermal module with its own microcontroller remains technically permissible. But it is not
the preferred target architecture if the Pi can read the thermal matrix directly.

---

## 15. Edge compute load and Raspberry Pi 4

The architecture must not presuppose that every future AI runs locally in real time
on a Pi 4.

The Vision Edge Node should therefore distinguish three classes:

### Mandatory local

- capture,
- time coordination,
- hardware health,
- offline spool,
- basic quality gate.

### Preferably local, if performant enough

- registration,
- plant mask,
- thermal mask,
- simple image and thermal metrics,
- changes against the last reference.

### May run centrally

- heavier image models,
- complex multivariate plant intelligence,
- long-term personal baseline,
- language-model explanation,
- forecast and self-evaluation.

The concrete split is decided by benchmarks on real target hardware, not
by an architectural assumption.

---

## 16. The product boundary remains unchanged

The new sensor fusion extends observation quality, not control rights.

The following still applies:

```text
see
  -> measure
  -> compare
  -> detect an anomaly
  -> merge evidence
  -> explain
  -> human decides
```

Not part of this concept:

```text
camera detects stress
  -> automatically dim the light
```

If AutoFlower later controls devices itself, that still requires a separate
product, safety and architecture decision.

---

## 17. Effects on existing documents and work packages

### `CAMERA_EDGE_NODE.md`

Remains valid as the MVP foundation. Today's single-camera runtime is stage 1 of the Vision
Edge Node.

The later build-out must lift the previous assumption `one camera per edge node`.

### `KI_VISION_HARDWAREPLAN.md`

The hardware plan leads on source variants, image metrics, registration and quality
gates. This document adds the technical edge details within that framework.

Thermal is no longer just an unspecified later build-out, but the preferred
target path for spatial plant response.

### `PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`

The mandatory function `Infrarot-Blatttemperatur` (infrared leaf temperature) there remains.

The hardware strategy is made more precise:

1. NCIR/MLX90614 as a simple first measurement channel,
2. thermal array as the preferred spatial build-out stage,
3. RGB/thermal fusion as the highest-quality form of observation.

### Work packages

The rebuild of the edge model is run as a work package of its own. Existing camera and
plant intelligence packages remain technical prerequisites.

---

## 18. Acceptance of the target picture

The concept is technically implemented when at least the following statements are true:

1. A Vision Edge Node can reliably identify and operate more than one camera.
2. Every visual source has an explicit role.
3. Several sources can be assigned to a shared plant observation.
4. Missing sources lead to a visibly incomplete observation and not to
   invented evidence.
5. An MLX90640 or equivalent thermal array can deliver its raw temperature matrix.
6. RGB and thermal sources can be evaluated together geometrically or report
   transparently when registration is not reliable.
7. Thermal metrics, where possible, use only detected plant area.
8. Camera shifts can block comparative metrics.
9. Sensor values from other nodes can be assigned temporally to the same observation as
   context.
10. None of the new observations directly triggers device control.

---

## 19. Core idea

The Raspberry Pi is in future not simply the computer a webcam is plugged into.

It becomes the **plant's sensor-fusion node**.

It sees the canopy from above, optionally from below, and spatially in the infrared. From this it produces
a quality-assured, temporally coherent observation. Only this
observation is merged with climate, water balance, grow phase and history.

This turns several cameras and sensors into not a jumble of individual features, but
a unified view of the plant's state and development.
