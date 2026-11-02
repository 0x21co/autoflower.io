# AutoFlower — AI Context Entrypoint

> **READ THIS FIRST in every new ChatGPT, Codex or other AI development session.**

This file is the short entrypoint into the product context. Do not reconstruct the product strategy from old chats or infer it from the current UI alone.

## 1. Source-of-truth order

Before making product, UX or implementation decisions, use this precedence:

1. **`docs/product/PRODUCT_CONCEPT.md`** — long-lived product strategy and commercial direction
2. **`docs/product/UX_VISION.md`** — target user experience and information architecture
3. **`docs/product/CURRENT_IMPLEMENTATION.md`** — current migration / implementation status
4. **`docs/SPEC.md`** — detailed functional/domain specification
5. **`docs/ARCHITECTURE.md`** and ADRs — technical architecture decisions
6. **`docs/BENUTZERHANDBUCH.md`** — current/legacy user-facing behavior and operational details
7. Other repository documentation and code
8. Old chats / historic discussion

If sources conflict, prefer the higher item unless a newer explicit project decision updates it.

**Do not silently override the canonical product documents because the current implementation looks different.** The code can represent an older UX that is actively being migrated.

## 2. Core identity

Project: **AutoFlower**

Product category: **Grow Companion / Grow Intelligence**

Creator/community brand: **Grower’s Journey**  
Tagline: **From Seed to Harvest**

Core positioning:

> **Sensors tell you what is happening. motherplant tells you what it means.**

Primary user question:

> **Geht es meinen Pflanzen gut?**

The product must answer this before exposing technical detail.

## 3. Do not redesign from scratch

The repository already contains a substantial system, including monitoring, time-series data, target ranges, zones, event history, images, timelapse, AI, recommendations, safety and automation capabilities.

The strategic direction is **not** to throw away the backend/domain architecture and start again.

The intended transformation is:

> **Existing Grow OS capabilities → consumer Grow Companion experience**

Preserve valuable technical depth and move it behind progressive disclosure.

## 4. Product sequence

Current strategic sequence:

**Observe → Understand → Recommend → Act**

Longer-term:

**Observe → Predict → Act → Learn**

Monitoring and interpretation are the primary consumer promise. Full automation is a later layer, even if technical automation already exists.

## 5. UX navigation target

The target primary navigation is:

- **Grow**
- **Timeline**
- **Insights**
- **Camera**
- **Mehr / More**

Do not re-expand the primary navigation into technical modules unless there is a very strong product reason and the canonical UX document is updated.

### Grow

Answers:

- Is everything okay?
- What matters right now?
- Do I need to do something?

### Timeline

The chronological story of the grow: automatic events, watering, feeding, plant work, images, observations and meaningful system events.

### Insights

Interpretation, trends, recommendations, explainability and contextual assistant.

### Camera

Visual Grow History: current image, historical comparison, visual changes and timelapse.

### More

Grow settings, zones, hardware, reports, automation, system and advanced tools.

## 6. UX operating principles

Always prefer this order:

1. meaning
2. status
3. explanation
4. action
5. raw data

Examples:

Prefer:

> `24.8 °C — Optimal`

instead of only:

> `24.8 °C`

Prefer:

> `We haven’t heard from your canopy sensor for 10 minutes.`

instead of:

> `Sensor heartbeat timeout.`

Prefer a measurement location such as **Canopy** over a sensor/device identifier in default UI.

## 7. Zones are not sensors

A zone is a **place of measurement**.

Typical zones:

- Room
- Intake
- Canopy
- Root Zone
- Exhaust

The sensor is the technical source underneath the zone.

Do not collapse these concepts in UI or domain reasoning.

## 8. AI behavior

Do not build a generic cannabis chatbot as the primary AI experience.

AI value comes from real grow context:

- grow day
- phase
- genetics/type when known
- light schedule
- zones
- historic climate
- watering / feeding / plant events
- photos
- current alerts
- previous patterns

AI should be contextual and explainable.

Every recommendation should be traceable through:

- observation
- evidence
- interpretation
- action

Do not present ambiguous image interpretation as a certain diagnosis.

## 9. Deterministic logic first

Use existing deterministic logic for facts that can be computed reliably:

- thresholds
- target bands
- VPD / derived metrics
- statistics
- trend calculations
- rule evaluation
- safety decisions

Use language/vision models where interpretation, summarization, conversation or image understanding genuinely adds value.

Do not move deterministic safety truth into an LLM prompt.

## 10. Safety invariants

Do not weaken these principles during UX simplification:

- one central monitoring truth
- explicit safety policy
- AI cannot bypass actuation safety
- local fallback for critical control
- missing data is not zero
- loading, empty and error are different states
- evidence/audit history remains trustworthy

Consumer simplicity is achieved by **presentation**, not by deleting safety architecture.

## 11. Hardware user experience

Normal customers should not need to:

- SSH
- flash firmware manually
- manage Docker
- configure MQTT
- know GPIO
- enter cloud AI API keys

Target future setup:

> plug in Node → discover / QR → Wi-Fi → choose zone → done

Raspberry Pi / ESP32 remain useful development/reference technologies, not the desired mass-market mental model.

## 12. Camera strategy

Do not reduce Camera to a gallery or webcam.

The product concept is **Visual Grow History**:

- daily visual record
- compare today vs. past
- growth tracking
- visual change detection
- timelapse
- shareable grow story

## 13. Commercial direction

Target customer first:

> ambitious homegrower with 1–3 plants, good equipment, high interest in avoiding mistakes, but no desire to administer an IoT platform.

Working business model hypothesis:

- free/basic journal layer
- paid hardware
- recurring Intelligence subscription
- premium Vision / Automation later

Do not treat current price hypotheses as fixed commitments.

## 14. Open-source direction

Preferred strategy is **open core / open ecosystem**, not automatically full open source.

Potential open components:

- protocol
- API / MQTT contracts
- SDK
- integrations
- selected firmware

Potential proprietary differentiation:

- cloud
- Intelligence Engine
- vision
- consumer UX
- aggregate grow intelligence
- advanced commercial automation

## 15. Visual direction

Avoid stereotypical cannabis aesthetics.

No:

- Rasta visual language
- weed-leaf overload
- neon stoner branding
- “420” gimmicks

Desired feel:

> **Apple Health × Whoop × modern smart-home app × plants**

The current restrained motherplant/Slash design basis should generally be evolved rather than discarded.

## 16. Language direction

Copy should be:

- friendly but not marketing-heavy
- calm
- direct
- understandable
- focused on what a grower needs to know

The application currently uses German source text as a translation key for German → English. When introducing new UI text, preserve the project’s translation behavior or deliberately migrate it; do not accidentally leave a half-translated interface.

## 17. Current migration rule

The current codebase may still expose legacy routes and technical screens. During migration, prefer:

- preserve existing backend endpoints
- preserve existing advanced pages where useful
- introduce new consumer composition above them
- remap navigation incrementally
- avoid unnecessary big-bang backend rewrites

Legacy routes can remain as deeper destinations while the primary experience changes.

## 18. Implementation workflow

When working on the actual application:

1. Read this file.
2. Read `PRODUCT_CONCEPT.md` and `UX_VISION.md` for the area being changed.
3. Read `CURRENT_IMPLEMENTATION.md`.
4. Inspect the actual current branch/code before claiming what is implemented.
5. Run relevant typecheck/lint/tests/build where available.
6. Test in the running development environment when UI behavior matters.
7. Preserve existing domain/safety invariants.
8. Update `CURRENT_IMPLEMENTATION.md` when a meaningful migration milestone changes.
9. Update canonical product documents only when a product decision genuinely changes.

## 19. Rules for new AI sessions

### Do

- use repository documents as durable memory
- distinguish target state from current state
- inspect code before making exact implementation claims
- make concrete product decisions consistent with the canonical direction
- protect advanced functionality through progressive disclosure
- keep the consumer journey understandable

### Do not

- restart product strategy from a blank page every session
- infer the entire product from current navigation labels
- replace explainable logic with vague AI behavior
- expose device IDs, MQTT or API configuration as default consumer UX
- make AI the only way to understand the grow
- merge untested product changes just because the design direction is correct

## 20. One-paragraph session summary

AutoFlower is evolving from a technically capable local-first Grow OS into a consumer-friendly Grow Companion. The underlying monitoring, zone, time-series, safety, AI, camera and automation capabilities are assets and should largely be preserved. The primary user experience is organized into Grow, Timeline, Insights, Camera and More. The product first explains how the grow is doing and what matters, then reveals raw data and technical depth on demand. AI is contextual and explainable rather than a generic chatbot. Camera is Visual Grow History. Automation comes after trust and understanding. The initial customer is the ambitious normal homegrower, while the internal architecture remains extensible beyond cannabis.
