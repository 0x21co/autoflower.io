# WP-246 — Vision Edge sensor fusion

**Status:** TODO  
**Dependencies:** WP-233, WP-234, WP-236, WP-237, WP-239, WP-240  
**Concept:** [`VISION_EDGE_SENSOR_FUSION.md`](VISION_EDGE_SENSOR_FUSION.md)

---

## Goal

Extend today's Raspberry Pi Camera Edge Node into a **Vision Edge Node** that can run
several visual sources with fixed roles, merge them in time and deliver them to AutoFlower as one
shared plant observation.

The work package creates the technical foundation for:

- `canopy_rgb`,
- `under_canopy_rgb`,
- `canopy_thermal`,
- shared observation bundles,
- later RGB/thermal fusion,
- uniform integration into plant intelligence.

The existing single-camera function remains valid and must stay fully
backward compatible.

---

## Scope

### 1. Several cameras per edge node

The edge node must no longer be structurally fixed to exactly one camera.

Each camera has at least:

- stable hardware ID,
- logical ID,
- role,
- resolution,
- camera settings,
- health state,
- capture schedule.

Possible roles:

```text
canopy_rgb
under_canopy_rgb
side_rgb
macro_bud
```

For this WP, at least `canopy_rgb` and `under_canopy_rgb` must be supported.

### 2. Thermal source as a visual sensor type of its own

An MLX90640 or equivalent thermal array is supported as a source type of its own.

Minimum requirements:

- capture the raw temperature matrix,
- store the capture time,
- identify the source unambiguously,
- transport quality/error status,
- be able to compute min/max/median and simple distribution values locally.

Intended role:

```text
canopy_thermal
```

### 3. NCIR stays a separate sensor type

The existing NCIR/MLX90614 is not modelled as a thermal image.

It remains a simple IR measurement channel (`ir_point`) and can still run on a normal
sensor node.

Plant intelligence must be able to distinguish both sources:

```text
ir_point
thermal_frame
```

### 4. Shared capture cycle

Several visual sources can be assigned to a shared scheduled
observation.

Example:

```text
10:00:00 canopy_rgb
10:00:02 under_canopy_rgb
10:00:03 canopy_thermal
```

A configurable maximum time deviation decides whether the sources still belong to the same
observation.

### 5. Observation bundle

A new logical object connects the sources of a shared observation time.

Minimum content:

- `observation_id`,
- grow/zone reference,
- nominal capture time,
- sources present,
- sources missing,
- quality state,
- references to media/thermal data,
- references to metrics already computed.

The bundle should not duplicate existing raw data if stable references are enough.

### 6. Handle an incomplete observation explicitly

If a camera or thermal source fails, the bundle is neither discarded nor
artificially completed.

Example:

```text
canopy_rgb:       OK
under_canopy_rgb: MISSING
canopy_thermal:   OK
```

Downstream evaluation may only make statements for which the evidence is present.

### 7. Quality gates per source

The existing image quality check is applied per camera.

For thermal at least:

- plausible matrix present,
- no predominantly invalid values,
- sensor responds within the capture window,
- temperature range is technically plausible.

### 8. Camera continuity

For comparative image metrics, the edge/media path must be able to detect changes of
perspective.

Minimum states:

- comparable,
- possibly moved,
- not registrable,
- new reference required.

For `not registrable`, growth/area comparisons are not published as valid new
measured values.

### 9. Prepare RGB/thermal registration

The data model and the edge interfaces must allow a geometric assignment between
`canopy_rgb` and `canopy_thermal`.

A fully production-ready segmentation/registration AI is not necessarily part of
this package. The technical contract for:

- transformation parameters,
- registration quality,
- plant mask,
- thermal mask

must nevertheless be in place.

### 10. First thermal metrics

At least the following reproducible metrics should be possible from a valid thermal source:

```text
canopy_temp_p50
canopy_temp_p90
thermal_spread
hotspot_area
```

`leaf_air_delta` and `leaf_vpd` may only be generated once time-matched
air values are available.

Metrics carry source, zone, time and quality.

### 11. Integration into the shared observation contract

The observation bundle must be compatible with WP-239 / the shared observation contract.

Plant intelligence must be able to read visual, thermal and classic sensor data together without a separate
special world.

---

## Hardware guideline

### MVP

```text
Raspberry Pi + 1 x canopy_rgb
```

### Extension

```text
Raspberry Pi + canopy_rgb + MLX90640
```

### Target picture

```text
Raspberry Pi
  + canopy_rgb
  + under_canopy_rgb
  + canopy_thermal (MLX90640)
```

Thermal directly on the Pi is preferred, provided the target hardware and the Linux driver allow
stable operation.

---

## Not part of this work package

- automatic device control from images or thermal values,
- full disease classification,
- yield forecast in grams,
- macro trichome detection,
- mandatory plant identity for multi-plant grows,
- building a training-data-based global diagnostic model,
- complete relocation of plant intelligence to the Raspberry Pi.

---

## UX/product requirements

The interface should not present the hardware as `Kamera 1`, `Kamera 2`, but
by its role.

Example (UI text in German):

```text
Bestandskamera            verbunden
Unterdach-Kamera          verbunden
Thermal-Sensor            verbunden
```

A failure should appear in an understandable way:

> Unterdach-Kamera hat für diese Beobachtung kein Bild geliefert. Die Auswertung des
> oberen Bestands und der Thermalwerte bleibt verfügbar.
>
> *(English: The under-canopy camera delivered no image for this observation. The evaluation of
> the upper canopy and of the thermal values remains available.)*

For a moved camera:

> Die Bestandskamera wurde vermutlich bewegt. Wachstumsvergleiche sind pausiert, bis die
> Position bestätigt oder eine neue Referenz übernommen wurde.
>
> *(English: The canopy camera was probably moved. Growth comparisons are paused until the
> position has been confirmed or a new reference has been adopted.)*

---

## Acceptance criteria

1. An edge node can reliably distinguish at least two UVC/CSI cameras at the same time.
2. Both cameras have explicit roles and separate settings.
3. An MLX90640 or equivalent thermal array can be operated as a third source.
4. NCIR/MLX90614 remains functionally separate from thermal frames.
5. A shared capture cycle produces a unique `observation_id`.
6. Individual missing sources are marked explicitly.
7. Existing single-camera installations keep working without a hardware migration.
8. At least `canopy_temp_p50`, `canopy_temp_p90`, `thermal_spread` and `hotspot_area`
   can be generated from valid thermal frames.
9. Comparative RGB metrics are not blindly continued when a camera shift is detected.
10. Data model and interfaces allow later RGB/thermal registration.
11. Observation bundles can be read by the shared observation contract.
12. No new function in this WP has a direct path to device control.

---

## Implementation note

This package should not be implemented as a big bang.

Sensible order:

```text
246a multi-camera model + roles
246b synchronized observation bundles
246c thermal source + raw matrix
246d first thermal metrics
246e camera continuity
246f RGB/thermal registration contract
```

Each stage must stay compatible with the existing single-camera edge setup.
