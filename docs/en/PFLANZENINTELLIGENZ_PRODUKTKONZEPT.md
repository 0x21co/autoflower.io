# Plant intelligence — product concept and decision basis

> **Document precedence (2026-09-08):** This document is the leading source for
> product role, benefit and limits. The [AI vision hardware plan](KI_VISION_HARDWAREPLAN.md)
> makes hardware, image details and the cloud/edge data flow concrete.
> Package status, mapping PI/WP/A–N and dependencies stand exclusively in the task list (GitHub issues).
> Historical control drafts justify no functions of this product.

**As of:** 2026-09-08 · **Status:** product concept for management, product management and
implementation · **Scope:** observing evaluation, no device control

## 1. Management summary

AutoFlower is evolving from a platform for measurements, images and individual
warnings into an **observing plant intelligence**.

The new feature joins four perspectives:

1. **Environment:** air temperature, humidity, VPD, light measurement and further climate data.
2. **Plant response:** infrared leaf temperature and key figures derived from it.
3. **Water balance:** substrate moisture and optionally the weight of the pot.
4. **Visual development:** comparable images, plant area and growth rate.

From these time series the product recognizes states, changes and unusual
combinations. It explains its notices with the underlying data and later checks
whether its own forecasts came true.

**The product neither knows nor controls fans, lamps, pumps or other actuators.**
It therefore evaluates no device actions and claims no cause-effect relationship
that it cannot observe. Invisible interventions of a third-party controller remain an
expressly stated uncertainty.

The immediate customer benefit:

* recognize changes earlier than they stand out in a single value or to the naked eye,
* evaluate climate not in isolation but together with the actual plant response,
* make water consumption and growth understandable over time,
* deliver notices instead of unconnected charts,
* show traceably which data a notice rests on,
* make the reliability of its own forecasts measurable.

## 2. What the feature makes of the overall product

### Today: showing data

The operator sees measurements, images and warnings. They must combine for themselves
whether a conspicuous climate value, an image and a change of the plant belong together.

### With the new feature: understanding development

AutoFlower joins the data in time and space and answers step by step:

1. What is the state right now?
2. What is changing?
3. Is this change unusual for this grow?
4. Does the plant respond as well, or is only an environment sensor conspicuous?
5. Which development is likely next?
6. Did this forecast actually come true later?

The product thereby does not become an autonomous grow controller. It becomes a
**traceable observation and decision system for the operator**.

### Product promise

> AutoFlower recognizes relevant changes in environment, plant, water balance and image
> history, explains the evidence and measurably learns how reliable its own forecasts are.

This promise is deliberately narrower than "the AI knows what the plant lacks". A
diagnosis without reliable reference data would be risky technically and commercially.

## 3. What is evaluated

| Data area | Examples | Role in the product |
|---|---|---|
| Environment | air temperature, humidity, VPD, illuminance | Conditions around the plant |
| Plant response | leaf temperature, leaf-air difference, leaf-based VPD | direct response of the plant |
| Water balance | substrate moisture, optionally pot weight and weight loss | availability and consumption of water |
| Images | image quality, plant area, growth rate | visible development over time |
| Grow context | phase, variety/profile, target ranges, zone, manual events | meaning of the measurements in the concrete grow |
| Data quality | source, time, unit, calibration, quality | limit of what may be credibly stated |

### Infrared leaf temperature is a mandatory component

The leaf temperature is a physical measurement and is treated like any other sensor
value. It enables in particular:

* the difference between leaf and air temperature,
* a VPD closer to the plant,
* hints at changed transpiration,
* detecting unusual warming in the light window,
* comparing the plant response at a similar ambient climate.

The measurement needs a quality assessment. Field of view, distance, emissivity,
position and the question whether leaf surface was actually measured must not remain
invisible.

### Pot weight is an optional, valuable measurement channel

The weight of the pot can provide:

* weight loss per hour or day,
* probable irrigation events,
* change of water consumption,
* response after an irrigation,
* unusual deviations from the personal history.

It is not part of the critical MVP path. Hoses, support points, plant growth, vibration
and drift can invalidate the measurement. Pot weight therefore starts with a technical
pilot and a go/no-go decision, not immediately with a production function.

### Images become comparable observations

The existing description text of an image model remains a supplementary explanation. The
actual product value arises from reproducible time series:

* image quality and comparability,
* plant area (`canopy_cover`),
* growth rate (`growth_rate`),
* later possibly spatial temperature, color or homogeneity values.

Image key figures are at first observational. They produce notices and forecasts, but no
device actions.

## 4. How the evaluation works

```text
Sensors, IR, images, grow context
                  ↓
        common temporal classification
                  ↓
     quality-assured raw observations
                  ↓
        reproducible key figures
                  ↓
 State → trend → deviation → forecast
                  ↓
     Notice with evidence and uncertainty
                  ↓
 later check: forecast right or wrong?
```

### Stage 1 — State

The system describes the current state per grow and zone. It distinguishes measurement,
computed key figure and model-based statement.

Example:

> Air 26.1 °C, leaf 27.4 °C, leaf-air difference +1.3 °C. The last two comparison
> periods lay between −0.2 and +0.5 °C.

### Stage 2 — Trend

A single value is held against its own development:

* leaf temperature rises at a similar air temperature,
* plant area grows more slowly,
* substrate or pot loses water faster or slower,
* a difference occurs repeatedly at the same time of day.

### Stage 3 — multivariate anomaly

The system connects signals without hastily turning them into causality:

> For three days growth rate and water consumption have been falling simultaneously. The
> air VPD stayed in the personal normal range, but the leaf temperature in the light
> window repeatedly lay higher than usual.

That is stronger than three individual alarms and more honest than a disease diagnosis.

### Stage 4 — Forecast

With sufficient history, verifiable statements become possible:

* expected time of a weight or moisture range,
* likely continuation of a growth stagnation,
* expected course of leaf or air values in the next time window,
* probability that an anomaly was only a single outlier.

Every forecast names the period, evidence, uncertainty and the condition under which it
will later be evaluated as right or wrong.

### Stage 5 — Self-check

The system grades **neither the installation nor its device actions**, but its
own verifiable statements:

* How many forecasts were evaluable?
* How many lay within their stated band?
* For which measurands is the system reliable?
* Where was data missing or too poor?
* Did a model or software change alter the hit rate?

This prevents an AI that always sounds certain and never counts its errors.

## 5. What the feature expressly cannot do

The following are not part of the current product scope:

* switch devices or change setpoints,
* know fan, light or pump output, as long as no third-party system provides it,
* evaluate the effect of an unknown device action,
* automatically derive cause and effect from temporal coincidence,
* reliably diagnose diseases,
* replace missing sensors by guesses,
* derive a reliable trend from a single image.

An external controller can change the observed state without AutoFlower knowing about the
intervention. Statements therefore use wording like "occurred at the same time",
"followed" or "deviates together" — not "was caused by".

## 6. Why this is economically valuable

### Clear benefit instead of additional charts

The operator receives prioritized changes with evidence. They do not have to compare all
curves and images themselves every day.

### Earlier signal

Leaf temperature, water consumption and growth rate can change before a clearly visible
problem or a classic limit alarm arises.

### Trust as a product property

Every notice shows data origin, quality and uncertainty. Later the product reports its own
hit rate. That distinguishes it from assistants that produce plausible texts without
measurable accountability.

### Expansion without an architecture change

New sensors or image key figures are integrated as further qualified observations.
Analysis, history, evidence and self-check do not have to be reinvented for that.

### Sensible differentiation

The value does not lie in a single AI model. It lies in the personal, long-term and
explainable time series of a concrete grow. This data context is harder to replace than a
chat feature.

## 7. Product principles

1. **Observe before explaining.** Without a reliable time series, no strong statement.
2. **Trend before single value.** Changes are usually more telling than a universal limit.
3. **Plant response next to environment.** Climate alone does not describe how the plant
   copes with it.
4. **Origin and quality stay visible.** Measured, computed and modeled are never mixed.
5. **Correlation is not cause.** Unknown external actions are not invented.
6. **No diagnosis without evidence.** Notices name observations and sensible checks.
7. **No device control.** A later pure telemetry integration does not change this limit
   automatically.
8. **Optional sensors stay optional.** Pot weight may increase benefit but must not block
   the core value of the product.
9. **Every forecast must be verifiable.** Statements that cannot be checked are explanatory
   text, not a learnable product function.
10. **Poor data leads to restraint.** No value is better than false certainty.

## 8. Decisions of product management

### Already decided

| Decision | Stipulation |
|---|---|
| Product role | observing analysis and decision system |
| Device control | not part of it |
| IR leaf temperature | mandatory; MLX90640 preferred, practical validation open |
| Cloud/edge split | central platform evaluation; Pi optional vision node per the hardware plan |
| Pot weight | valuable, but optional and pilot-bound |
| Images | evaluated as comparable development |
| AI outputs | notices and forecasts, no autonomous actions |
| Self-grading | evaluates its own forecasts, not device actions |

### Still to be decided before implementation

1. **MVP interface:** a plant status page of its own or an extension of the dashboard?
2. **Thermal validation:** MLX90640 is the preferred target hardware per the hardware
   plan; NCIR/MLX90614 remains an alternative entry. Field of view, mounting,
   measurement quality and RGB/thermal registration are still to be validated on the real
   setup.
3. **Zone model:** is an IR measurement assigned to a zone, a plant or a camera
   perspective?
4. **Minimum history:** from when may the product speak of "unusual"?
5. **Notification:** which findings are only visible and which trigger an alert?
6. **Cloud use for images:** the existing explicit release stays; to be determined is which
   new evaluation is possible locally without an image model.
7. **User feedback:** how does the operator confirm or dismiss a notice without being
   forced into data upkeep?

None of these decisions justifies a diagnosis or control function in the MVP.

## 9. Work packages

The packages are cut so that each delivers a standalone, verifiable benefit.
The optional weight path does not block the mandatory path.

### PI-01 — Common observation contract

**Goal:** All evaluations receive values with unambiguous origin, zone, time,
unit and quality.

**Scope:**

* typed reference for raw measurement, derived key figure and model-based statement,
* common read path for current and historical observations,
* no merging of `measurement` and `derived_metric`,
* explicit handling of missing, stale and non-comparable values,
* migration of existing readers without changing the domain result.

**Acceptance:**

1. Temperature, VPD and a simulated new key figure are read through the same contract.
2. Origin and zone cannot be confused through name equality.
3. Missing or poor data deliver an evaluable reason.
4. Existing measurement and key-figure views work unchanged.

### PI-02 — Infrared leaf temperature

**Status (2026-09-11): rolled back.** The MLX90640 strand (WP-247/248/249/250/252/253/273)
was removed entirely, on user decision — the RGB/thermal coupling remained a rough
approximation without real calibration hardware that did not justify the ongoing
complexity. Details: WP-274. Goal and scope below stay as an
ambition in case the topic is taken up again with real calibration hardware —
they are **not a current implementation state**.

**Goal:** Leaf temperature becomes usable as a quality-assured physical quantity.

**Scope:**

* sensor capability and ingest for `leaf_temperature`; preferably MLX90640 with raw matrix,
  alternatively a qualified point measurement; thermal aggregates remain derived key figures,
* assignment to grow and zone,
* calibration and quality metadata,
* simulation driver,
* key figures `leaf_air_delta` and leaf-based VPD,
* history and basic plausibility check.

**Acceptance:**

1. Real and simulated measurements appear with unit, zone and quality.
2. Air and leaf values are combined only with a temporally matching data situation.
3. An invalid field of view or a stale value produces no falsely precise key figure.
4. History and comparison are usable without an AI provider.

### PI-03 — Comparable image key figures

**Goal:** Reproducible development time series arise from images.

**Scope:**

* quality gate and comparability,
* referencing and image registration,
* `canopy_cover` and `growth_rate`,
* zone, calculation version and input data as provenance,
* simulation or a fixed test image series,
* no path to the hardware.

**Acceptance:**

1. Unusable images are rejected with a reason.
2. Both key figures are reproducible on a real comparison series.
3. A software or parameter change stays traceable in the time series.
4. The key figures appear in the common observation contract from PI-01.

### PI-04 — Pot weight pilot

**Goal:** Prove whether pot weight is sufficiently reliable and economical under real
conditions.

**Scope:**

* evaluate hardware and mounting variants,
* test calibration, tare, drift, vibration and hose influence,
* ingest raw weight and quality status,
* derive weight rate and probable irrigation events as a prototype,
* go/no-go with measured error limits and costs.

**Acceptance:**

1. The pilot names repeatability, drift and typical disturbances.
2. A weight jump is stored as a "probable event" and not as a device action.
3. The decision for or against productization is justified with data.
4. A no-go blocks no other package.

### PI-05 — Plant state and multivariate findings

**Goal:** Understandable, evidenced notices arise from several time series.

**Scope:**

* state per grow and zone,
* personal baselines by time of day and phase,
* trend and deviation detection,
* connection of environment, leaf temperature, water balance and image development,
* evidence list, data quality and uncertainty per finding,
* neutral language without diagnosis and causality claim.

**Acceptance:**

1. A test course with simultaneously falling growth and water consumption produces a
   joint finding instead of unconnected individual alarms.
2. Every finding refers to concrete values and periods.
3. A missing data range visibly reduces the informative value.
4. Hidden external device actions are not issued as a known cause.

### PI-06 — Forecasts and self-grading

**Goal:** The product makes few verifiable forecasts and reports their quality.

**Scope:**

* initially narrowly defined forecast types,
* forecast horizon and uncertainty band,
* automatic later evaluation,
* hit rate, error and sample size,
* separate counting of non-evaluable forecasts,
* comparison across software and model versions.

**Acceptance:**

1. A deliberately wrong forecast worsens the reported quality.
2. Missing follow-up data is not counted as success or failure.
3. Hit rate and sample size always stand together.
4. No text model can override its own evaluation.

### PI-07 — Product interface and user feedback

**Goal:** The operator understands state, change, evidence and uncertainty without
analysis knowledge.

**Scope:**

* prioritized plant status,
* history behind every finding,
* clear separation of measurement, calculation and AI explanation,
* simple confirming, dismissing or commenting on a notice,
* display of forecast quality,
* understandable states with too little or poor data.

**Acceptance:**

1. A user can navigate from a notice to its evidence.
2. The interface shows "not enough data yet" instead of an artificial evaluation.
3. A notice is understandable without technical terms, the details remain verifiable.
4. Feedback is stored with context and version.

## 10. Recommended start and dependencies

The following overview describes the domain benefit path. The binding implementation
dependencies including the thermal path stand in the task list (GitHub issues).

```text
PI-01 Common observation contract
   ├── PI-02 Infrared leaf temperature
   ├── PI-03 Image key figures
   └── PI-04 Pot weight pilot (optional)

PI-01 + PI-02 ──→ PI-05 Plant state and findings
PI-03 ──────────→ extends PI-05, but does not block its first benefit
PI-05 ──────────→ PI-06 Forecasts and self-grading
PI-05 + PI-06 ──→ PI-07 complete product interface
```

**The first implementation step is PI-01.** In parallel the management decisions
from §8 as well as the hardware clarification for PI-02 and PI-04 can take place. PI-03 can
build on the existing camera foundation.

## 11. Measurable product success

For the first product stage no yield promises are used. Sensible success metrics are:

* share of technically usable leaf measurements,
* share of comparable reference images,
* time to detection of a prepared test case,
* share of findings with complete evidence,
* share of confirmed or helpfully rated notices,
* number and reasons of non-evaluable forecasts,
* forecast error and calibration with a sufficient sample,
* use of the history behind a finding.

## 12. Future expansion

### More observation quality

Several IR points, thermal images, better spatial image key figures, additional
water or light measurement and more robust personal baselines.

### Read-only context from third-party systems

Optionally, states of an existing controller, smart plugs or
Home Assistant installations can later be **read only**. That improves classification
but does not automatically lead to control rights. Reported, measured and presumed
states remain distinguishable.

### Better forecasts

With growing history, models can take time of day, phase, variety and season into account
more precisely. New models first run in shadow mode and are evaluated against
existing procedures.

### Learning across several grows

Personal comparisons within one installation come first. Learning across installations
needs consent, a privacy concept, data compatibility and protection against false
precision. It is not part of the first product stage.

### A possible later control decision

If the product is ever to control devices, that is a new product and
safety decision with an architecture of its own. It is not treated as a creeping
extension of this feature.

## 13. The decisive acceptance sentence

The feature has succeeded as a first product stage if an operator not only sees a
conspicuous value but receives a statement of this kind:

> "For three days plant area and water consumption have been growing more slowly than in
> the previous phase. The air values mostly stayed in the personal normal range, but the
> leaf temperature in the light window was more often above it. The statement rests on
> 72 leaf measurements and three comparable reference images. A cause is not proven by
> this; check measurement position, irrigation and light distance first."

This finding describes a past course and is not yet a forecast.
For forecast acceptance a separate statement comes in with target quantity, horizon,
uncertainty band and an evaluation criterion stored in advance. The system
later reports whether it came true or was not evaluable because of missing follow-up data.
