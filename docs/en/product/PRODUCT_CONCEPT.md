# AutoFlower — Product Concept

> **Status:** Canonical product source of truth  
> **Purpose:** Long-lived product decisions independent of the current implementation.  
> **Rule:** If an older chat, note, mockup or implementation detail conflicts with this document, this document wins until it is deliberately updated.

## 1. Product in one sentence

**motherplant is a Grow Companion that turns measurements, images, history and grow context into an understandable answer to one question: _How is my grow doing, what is changing, and do I need to do anything?_**

The product is not primarily a sensor dashboard, an IoT controller or a generic AI chatbot. Sensors and automation are infrastructure. The user-facing product is **Grow Intelligence**.

A useful positioning sentence is:

> **Sensors tell you what is happening. motherplant tells you what it means.**

Alternative short brand phrases:

- **motherplant understands your grow.**
- **Know your grow.**

## 1a. Two shapes of the product (ADR-0025, decided 2026-09-06)

The same platform ships in **two mutually exclusive shapes**. They differ in one thing that
matters to the user, and it is not a feature list — it is **whether the product can switch
anything**.

| | **A — local** | **B — remote** |
|---|---|---|
| What the customer owns | a hub (Raspberry Pi, NUC, PC) plus nodes | nodes only |
| Where the platform runs | in the customer's own network | on our server |
| Works without internet | **yes, completely** | no |
| Switches actuators | **yes** | **no** |
| Camera and image analysis | yes (USB camera) | **not yet** — see below |

**Shape B has no actuation path at all.** Not greyed out, not "temporarily unavailable" —
it does not exist in the API or the UI. This follows from ADR-0004: there is exactly one
code path to hardware, it sits behind the Safety Policy, and it lives next to the drivers.
Sending a switching decision across an internet link would separate the safety decision
from the actuator by a link that can fail — and fail precisely while a pump is running.

Shape B still delivers what §77.2 identifies as the larger reach: **perception is
vendor-independent, switching is not.** It measures, evaluates, explains and recommends;
a human carries out the recommendation.

**Today shape B has no camera**, and that is the honest limitation to state in any sales
conversation. The only camera driver is USB-attached (`camera_v4l2`); a network camera is
WP-189, deferred until the hardware exists. Without a camera there is no daily reference
image (§26) and therefore no image analysis (ADR-0019) — which is, per §77.3, the single
largest capability that works **without** actuator access. Until WP-189 lands, shape B is a
measurement record: numbers, curves, thresholds, alerts, and the assistant on top of them.

**Multi-tenancy is by isolation, not by a column.** Each customer gets their own complete
stack — own database, own broker, own network. There is no `tenant_id` anywhere in the
backend and there will not be while ADR-0025 stands. The trade-off is named in that ADR:
no cross-customer analysis is possible, and operations multiply per instance.

## 2. Product category

motherplant should own a category closer to **Grow Intelligence / Grow Companion** than to:

- Raspberry Pi grow monitoring
- IoT grow controller
- home-automation dashboard
- AI-powered cannabis chatbot
- AC Infinity clone

The implementation may contain all of those technical capabilities, but the customer should experience one coherent companion.

## 3. North-star user question

The primary question is:

> **Geht es meinen Pflanzen gut?**

The product should answer that question before presenting raw data.

The information hierarchy is therefore:

1. What is happening?
2. Is that good or bad for this grow right now?
3. What changed?
4. Do I need to act?
5. Why does motherplant say that?
6. Show me the raw data if I want to go deeper.

## 4. Initial target customer

The first commercial target is the **ambitious normal homegrower**, not an enterprise grower and not primarily a programmer.

Typical profile:

- 1–3 plants
- indoor grow, usually tent-based
- has already invested meaningful money in light, ventilation, tent and accessories
- checks the grow frequently
- wants to prevent mistakes and understand cause/effect
- is interested in data, but does not want to administer an IoT stack
- is willing to pay for useful hardware and a small recurring intelligence service

Power users remain important, but advanced depth must sit underneath a simple default experience.

## 5. Product evolution

The product should evolve in this order:

### Phase A — Observe → Understand → Recommend

- monitor grow conditions
- document events and photos
- understand context
- identify trends and anomalies
- explain what matters
- recommend an action when justified

### Phase B — Observe → Understand → Recommend → Act

- user-approved actions
- guarded automation
- explainable rules
- local safety enforcement

### Phase C — Observe → Predict → Act → Learn

- predictive signals where evidence is good enough
- learned effects from previous actions
- increasingly autonomous control within explicit safety boundaries

Automation is therefore a later layer on top of understanding, not the first product promise.

## 6. AI strategy

### 6.1 Do not build “ChatGPT for cannabis”

Generic cultivation questions are a commodity. The value is that motherplant knows **this specific grow**.

Useful context includes:

- strain / genetics when known
- photoperiod or autoflower
- plant age and grow day
- current phase
- light schedule
- tent / room context
- measurement zones
- temperature, RH and VPD history
- substrate / medium
- watering and feeding events
- environmental changes
- camera images
- previous grow events
- later: EC, CO₂, PPFD and additional sensors

### 6.2 AI should be embedded, not isolated

The main AI experience should appear where context already exists:

- on a metric
- inside an insight
- on a visual change
- after a recurring pattern
- when a recommendation is generated

A conversational assistant still exists, but it is secondary and contextual: **Ask motherplant about this**.

### 6.3 Classical software first

Most product intelligence should remain deterministic where possible:

- thresholds
- phase targets
- rules
- statistics
- derived metrics
- trends
- anomalies
- event correlation

Use LLMs / vision models for:

- interpretation
- explanation
- summarization
- conversation
- image understanding
- recommendation wording

A useful architectural rule is roughly:

> **90% deterministic product logic, AI where language or interpretation adds real value.**

### 6.4 Model/provider cost must be invisible to normal customers

A mainstream user should not need to paste an OpenAI, Anthropic or Gemini API key into the product.

Provider complexity is an implementation concern. Commercial pricing must absorb the model cost. Advanced/self-hosted users may retain provider configuration as an expert feature.

## 7. Explainability and trust

Every recommendation should be decomposable into:

1. **Observation** — what was detected?
2. **Evidence** — what data supports it?
3. **Interpretation** — why might it matter in this grow context?
4. **Action** — what, if anything, should the user do?

Example:

> Humidity has risen after lights-off on four of the last five nights. The increase begins about 20 minutes after lights-off. At the moment no action is required.

Then show:

- canopy humidity
- canopy temperature
- light schedule
- current phase
- relevant nights / history

AI must not present uncertain visual interpretation as a certain diagnosis.

Prefer:

> Possible visual change detected.

Avoid:

> Magnesium deficiency detected.

unless the evidence genuinely supports a high-confidence statement and the product is designed to make such a claim responsibly.

## 8. Measurement zones

A **zone is a place of measurement inside a grow**, not a sensor, device or architectural room.

This is a central product concept.

Example at the same moment:

- Room: 21.4 °C
- Intake: 21.9 °C
- Canopy: 25.2 °C
- Exhaust: 25.8 °C

A value without location can be misleading. Therefore the UI should foreground the place and hide technical sensor identity until advanced detail.

Core possible zones:

- Room
- Intake
- Canopy
- Root Zone
- Exhaust

User mental model:

> How is it in the canopy?

Technical model underneath:

> Which sensor produced that reading?

## 9. Camera / visual product strategy

The camera is not a webcam feature. It is **Visual Grow History**.

Daily or scheduled images create:

- a visual timeline
- today-vs-past comparison
- timelapses
- growth tracking
- visible change detection
- flower development history
- grow documentation
- shareable content

Long-term product concept:

> **Your Grow Story**

Visual history is both a user benefit and a potential differentiator. It also naturally feeds the creator/social loop.

## 10. Hardware strategy

### 10.1 Consumer rule

A normal customer should never have to:

- flash an ESP32
- SSH into a box
- manage Docker
- configure MQTT
- understand GPIO
- enter provider API keys

### 10.2 Desired consumer flow

Future hardware setup should feel like:

1. plug in motherplant Node
2. app discovers it or user scans QR code
3. connect Wi-Fi
4. assign measurement location / zone
5. done

### 10.3 Hardware roadmap

Do not begin with a custom PCB before validating demand.

Preferred sequence:

1. development/reference hardware on Raspberry Pi / ESP32
2. 20–50 preconfigured commodity-based kits
3. validate willingness to pay and setup friction
4. improve enclosure/provisioning
5. custom PCB or OEM hardware only when justified

Possible product names:

- **motherplant Node** — simple edge/sensor device
- **motherplant Hub** — optional local compute/control box

Raspberry Pi remains valuable as development/reference platform, but should not define the mass-market customer experience.

## 11. Edge + cloud architecture

The desired long-term architecture is hybrid, not purely local and not purely cloud:

```text
Tent / Grow
    ↓
Sensors & Camera
    ↓
motherplant Node / Hub
    ↓
Cloud services
    ↓
App
```

### Edge responsibilities

- measurement acquisition
- local buffering
- device connectivity
- safety-critical control
- future fallback rules

### Cloud responsibilities

- account experience
- history synchronization
- analytics
- AI / vision workloads where appropriate
- notifications
- cross-grow comparison
- aggregated intelligence

Critical automation must continue safely if internet or cloud services are unavailable.

The existing local-first architecture is therefore an asset, not something to discard. The commercial consumer experience can be layered on top of it.

## 12. Automation and autonomy

The underlying system may expose sophisticated rule engines, PID, safety policies and actuation. The consumer UX should not begin there.

Progressive autonomy:

- L0: observe only
- L1: recommendation
- L2: recommendation + approval workflow
- L3: guarded execution
- L4: broader autopilot within user limits
- L5: highly autonomous operation where safe and justified

The exact internal levels may evolve, but the principle remains:

> **Understanding and trust precede autonomy.**

Consumer-facing automation should be intent-based.

Prefer:

> Keep nighttime humidity under control.

Then:

> Increase exhaust airflow when humidity rises above your target range.

Avoid exposing raw rule syntax by default.

Advanced users can still access the underlying rule engine.

## 13. Safety principles

Safety is a core architectural capability and must not be weakened for UX simplicity.

Keep:

- a central source of truth for monitoring status
- explicit safety limits
- actuation gateway / policy enforcement
- local fallback behavior
- auditability
- distinction between missing data and zero
- distinction between loading, no data and error
- immutable automatic events where they serve as evidence

AI must never bypass safety policy to operate hardware.

## 14. Data model principle

Although the initial market is cannabis home growing, the internal product model should remain plant-agnostic where practical.

Prefer domain concepts such as:

- Plant
- Grow
- Zone
- Stage / Phase
- Environment
- Sensor
- Observation
- Event
- Action

Avoid unnecessarily baking cannabis into foundational technical names.

Potential future expansion:

- chillies
- tomatoes
- orchids
- indoor gardens
- small greenhouse use cases

Cannabis is the beachhead, not necessarily the permanent architectural boundary.

## 15. Commercial model

Working hypothesis:

**Freemium + Hardware + Subscription**

Possible structure to validate, not fixed pricing:

- manual grow journal / basic app: free
- Node: approximately €49–79
- sensor starter kit: approximately €99–149
- Intelligence subscription: approximately €5.99–9.99/month
- Vision / richer analysis: higher tier
- advanced automation: Pro
- additional zones / hardware integrations: Pro or hardware expansion

Potential revenue sources:

- hardware margin
- recurring intelligence subscription
- premium vision
- automation tier
- additional sensor/node sales
- later ecosystem/integration partnerships

The prices above are hypotheses to test, not commitments.

## 16. Open-source strategy

Do **not** default to fully open-sourcing the entire commercial product.

Preferred strategy: **open core / open ecosystem**.

Potentially open:

- hardware protocol
- MQTT/API contracts
- SDK
- integrations
- selected node firmware
- plugin mechanisms

Keep proprietary where commercial differentiation is strongest:

- hosted cloud
- Intelligence Engine
- vision pipeline
- polished consumer/mobile experience
- aggregate Grow Knowledge / analytics
- advanced commercial automation features

Open components can be expanded later. Closing an already fully open product is much harder.

## 17. Long-term data moat

With explicit consent and privacy-safe aggregation, motherplant could build a unique dataset of real grows:

- strain / type
- stage
- environment
- watering
- sensor patterns
- visual history
- interventions
- outcomes

This can later support:

- comparison with similar grows
- better baselines
- stronger anomaly detection
- more contextual recommendations
- predictions grounded in observed grow histories

This is a long-term strategic moat, not a claim the product should make before the dataset exists.

## 18. Brand architecture and social strategy

### Product brand

**AutoFlower**

### Creator / story / community brand

**Grower’s Journey**  
Tagline: **From Seed to Harvest**

The creator channel should not become a product release-notes channel. The real grow is the story; motherplant appears naturally as the tool used to understand and document it.

Good content directions:

- My first indoor grow — monitored by AI
- Can AI tell when a plant needs water?
- I measured everything in my grow for 30 days
- What really happens in the tent at night?
- 200 W grow: every number after 12 weeks
- Can a camera notice plant changes before I do?

Preferred channel strategy:

- YouTube as primary long-form channel
- derive Shorts / TikTok / Reels from long-form material
- use AI for transcripts, clip selection, captions, titles and descriptions

Product/content flywheel:

```text
Real grow
  ↓
YouTube / social story
  ↓
Audience discovers motherplant
  ↓
Testers and customers
  ↓
Feedback + data
  ↓
Product improves
  ↓
New features and new stories
```

## 19. Validation roadmap

A useful commercial validation sequence:

### Month 1

- consumer UX and positioning
- clarify value proposition

### Month 2

- use the product on the founder's real grow
- launch / develop Grower’s Journey content

### Month 3

- daily insights
- alerts
- recruit 20–50 testers

### Month 4

- camera / timeline experience
- waitlist and customer interviews

### Month 5

- preconfigured sensor node / starter kit
- attempt to sell 20–50 kits

### Month 6

- test paid Intelligence subscription

Key validation questions:

- Will 50 people pay roughly €99 for a starter kit?
- Will a meaningful portion then pay approximately €5–10/month for Intelligence?

## 20. Product non-goals for the current consumer phase

Do not optimize the primary experience around:

- raw MQTT administration
- API-key setup
- GPIO configuration
- giant analytics dashboards
- dozens of charts on Home
- a standalone generic AI chatbot
- automation-rule authoring as the first experience
- device IDs as primary labels
- enterprise cultivation workflows
- stereotypical cannabis branding

## 21. Visual brand direction

Avoid:

- Rasta aesthetics
- weed-leaf overload
- neon green-on-black “420” visual language
- stoner-brand clichés

Desired feel:

> **Apple Health × Whoop × modern smart-home app × plants**

Current Slash/motherplant visual foundations are broadly compatible:

- dark neutral canvas
- restrained green accent
- generous whitespace
- large important numbers
- simple surfaces instead of decorative shadows
- Serif for editorial / reflective moments
- Sans for functional UI
- plant photography provides organic color

## 22. Product language

Backend language must be translated into human intent.

Prefer:

> Your VPD is right where it should be.

Instead of:

> VPD value is within configured threshold.

Prefer:

> It’s getting warmer than usual.

Instead of:

> Temperature threshold exceeded.

Prefer:

> We haven’t heard from your canopy sensor for 10 minutes.

Instead of:

> Sensor data unavailable / heartbeat failure.

Marketing should be restrained. The product should sound clear, calm and useful rather than promotional.

## 23. Core product promise

A normal customer should ultimately describe motherplant like this:

> **I can see how my grow is doing at any time. motherplant notices changes, explains what they mean, tells me when something needs attention and documents the whole grow automatically.**

A power user may then discover that underneath this simple experience sits a serious system with time-series data, zones, rules, safety, PID, cameras, auditability and hardware abstraction.

That order is intentional.
