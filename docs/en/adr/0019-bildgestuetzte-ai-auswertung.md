# ADR-0019 — Images are evaluated like measurements, not like a chat attachment

**Date:** 2026-08-29 · **Status:** accepted · **Spec:** §26, §27, §55, §61, §62, §77

## Context

Spec §27 provides computer vision as a "later expansion stage" and names classical
image processing for it: plant area, growth rate, color changes,
canopy homogeneity. At the time of the spec that was the only realistic way.

Meanwhile multimodal models are available that can describe an image directly and link it to
context. The user wants exactly that: not just have the camera capture, but evaluate the images
**together with the measurements** and get hints from them: "when do I need to water", "does this look normal".

The occasion is concrete. In a typical setup (AC Infinity AI+ with SANlight, see §77)
a manufacturer controller already controls light, exhaust and circulation via proprietary
cables. The platform has no access to these actuators and will not get any. What
it can deliver is perception: substrate moisture, an independent second measurement of the
air values, and images. **Image evaluation is thus no add-on but, for a large
part of users, the main benefit.**

The question of this ADR is not *whether* but *where* the result ends up.

**A: Image as an attachment in the assistant dialog.** The user uploads an image, the model
answers in the chat. Cheap to build. But the result is gone afterwards: not in the
timeline, not in the report, not in the grow comparison, not reproducible. A statement about
the grow that exists only in the conversation history is worthless for §41 (grow report) and §42
(comparison), and §56 demands that nothing happens silently.

**B: A separate vision service next to the AI provider abstraction.** A separate path with
its own model, own configuration, own error handling. Breaks ADR-0005: then there
are two places where a model is configured and two places where a
provider SDK is imported.

**C: An image observation is a persisted row like a measurement.**

## Decision

**C.**

### 1. The evaluation runs via `AIProvider`, not beside it

The protocol from ADR-0005 gets an image-capable method. No second configuration place,
no provider SDK outside `backend/ai/providers/`. A provider that cannot do images
reports that via a capability query; the function is then dropped, as insights
are dropped without a provider. **Without a configured provider the platform stays fully
functional**; camera, images and timelapse (WP-028) do not depend on AI.

Local is the reference (§62): a vision model under Ollama. That is the way in which
"Local First" also holds for images.

> **Addendum 2026-09-04 (WP-155): this paragraph no longer applies.** See "Addendum: image
> evaluation is cloud-only" at the end of this document. The paragraph stays because
> a changed decision is supplemented and not overwritten; whoever wants to know
> why it was once different should be able to read it.

### 2. The result is an observation, not an action

§27 already says it, and it stays so: an image evaluation produces **observations**. If an action is to
arise from it, it goes the way of any other AI output, as a
`Recommendation` (§55) with status `new` that a human accepts or rejects, and afterwards
through the `ActuationGateway` (ADR-0004). **There is no path from image to hardware.**

With images this matters more than with numbers: a model that mistakes a light reflection for
mildew would otherwise reroute an installation.

### 3. Every observation is reproducible or it does not count

Stored per evaluation: the evaluated image (foreign key), the time, the
provider used **and the model identifier**, the **version of the prompt template**, the
raw text of the response and the structured fields from it.

The reason is §42. A grow comparison over three months is worthless if in between
a different model silently answered and nobody can see it. Prompt templates live versioned
in the repo anyway (ADR-0005); here the version is written along.

### 4. The reference image is evaluated, not every interval image

Per ADR-0009 a grow produces around 50 images a day, over 90 days about 4,500. Giving every one of them
to a multimodal model would be expensive with a cloud provider and, with a
local model on Raspberry-Pi class, simply infeasible.

By default **the daily reference image** (§26) is therefore evaluated, one image per
day, always at the same time of day so the series is comparable. In addition: manually
triggered evaluation of any image. Everything else is configuration, not
default.

### 5. Images leave the house only after explicit approval

A measurement is a number. An image shows a home, an installation, a yield; it is
this project's data category whose outflow is least recoverable.

A cloud provider therefore gets images **only** if that is explicitly switched on
(a separate switch, not switched along with the general provider selection, default
**off**). A local provider is not affected. Switching it on is an audited change (§56).

### 6. Image evaluation has a cost cap of its own

Analogous to the S3 cap (ADR-0016) and for the same reason: a recurring
automatic process that costs money needs a limit before it runs for the first time,
not after. Without a set cap, automatic evaluation against a
cloud provider does not start.

## Consequences

- §27 is not replaced but extended: classical image measures (canopy area in
  percent) and model statements are two sources of the same observation table. The
  classical measurement is the more reproducible of the two and remains provided for.
- A model change does not devalue the history, but it makes it **visibly
  inconsistent**. That is intended: a curve from two models must not
  look like one from one.
- WP-028a/b (image storage, camera) are a hard prerequisite; without images no
  image evaluation. WP-034 (AI provider abstraction) is already in place.
- The report (§41) and the comparison (§42) get a new source and must know
  that its rows name a model. A report that presents model statements like measurements
  would be a claim of accuracy that nobody can substantiate.


## Addendum 2026-09-04: image evaluation is cloud-only (WP-155)

**Section 1 is changed: a local vision model is no longer a reference path but
no path at all.** `ai_vision_provider` no longer offers `ollama`.

**The reason is in the prompt itself.** `ai/prompts.py` expressly demands restraint for images:
"Name only what you see; make no disease diagnosis and guess no
cause. A reflection is not an infestation." Exactly there small local image models are
weakest. They do not describe, they guess: brown edges become "nutrient deficiency",
a light reflection becomes "mildew". Section 2 of this document already names this case as
the dangerous one; it has occurred, just one level earlier than expected.

**And it is the only surface that runs by itself.** The assistant is asked; the
image evaluation runs up to `ai_vision_daily_limit` times a day without intervention. An image model
needs considerably more computing time than a text model; on a hub that also serves
a control loop, that is the most expensive surface of all.

**An option the documentation advises against is chosen anyway.** That is why it was
removed and not given a warning.

**What remains unchanged:** `ai_vision_cloud_allowed` keeps its meaning. The
explicit approval to give images out of the house remains a decision of its own and is not
coupled to the provider choice for text (section 5). Whoever does not give it
has no image evaluation, and that is a valid operating state, not an error.

**What "Local First" means here.** The core function never depended on image evaluation:
camera, image storage and timelapse run without it, and §2 is preserved. What
is dropped is an interpretation, not a function of the installation.
