# AutoFlower — Concept: explainability before data

> **Status:** Umbrella concept. The follow-up questions of 16 September 2026 confirm the
> basic direction and make it concrete in two detail concepts:
> [Climate automation](REGELBETRIEB_UX_KONZEPT.md) and
> [Experience](ERFAHRUNG_UX_KONZEPT.md). Where details differ, the more recent detail
> concepts apply.
> **Relation to other docs:** `UX_VISION.md` is the canonical target UX (English,
> principles). This document translates these principles concretely to three areas that
> the user reported as confusing on 2026-09-15: the rule assistant
> (`/ai-modus`), "Experience" (`/digital-twin`) and the automation wizard
> (`/automations`). On conflict `UX_VISION.md` wins; this document must not
> contradict it, only make it concrete.

## 0. The trigger

The user clicked through three areas and reported a recurring pattern — summarized in
spirit:

- I do not know beforehand what a button does. I do not know afterwards whether it
  worked. I do not know what happens on repeated clicking.
- I see numbers and technical terms (uncertainty, model weight, effect at +10 %,
  "is controlled by N rules") without it being clear what they mean for me.
- Notice texts sound like a deficiency or a purchase prompt
  ("Without supply-air cooling/dehumidifier the mode can …"), although the system is
  running normally — that unsettles instead of helping.
- A piece of information helps only if it answers one of the three questions: **Do I
  need to do something? Is everything normal — and why do I trust it? What has the
  installation just done/learned, and why?** Everything else is a candidate to omit.

This is not a single case on three pages, but a missing repeat check in the previous
feature process: new images/numbers were built but never checked against the question
"does this help the user right now". `UX_VISION.md` §16/§26/§28/§34 already says so —
it was just not implemented consistently for these three areas.

## 1. The test for every page / every button (binding from now on)

Before building a new UI element — and when reviewing the three named areas — the
following questions must be answerable with "yes". If not: change the text/image or
omit it, do not implement and hope.

1. **Before:** Does it say in plain words *next to* the button (not only on hover) what
   happens on click?
2. **After:** Does the user see visibly (not only through a silent reload) whether it
   worked and what the result was?
3. **Repeatability:** Is it clear — or technically enforced — what happens on 2×/3×
   clicking? Unwanted duplication is a bug, not a UX question, and must be prevented
   technically, not merely explained.
4. **Benefit:** Does this number/text answer one of the three questions from section 0?
   If not: out, or hide behind "Details" (`UX_VISION.md` §31, §23 progressive
   disclosure).
5. **Tone:** Does the text separate clearly between "real problem" (red, calling for
   action) and "mere capability limit, no error" (neutral, informative)? No text may
   create purchase pressure or unfounded uncertainty when the system runs normally.
6. **Language:** No technical term without a translation into everyday language
   (`UX_VISION.md` §26, §28). The same quantity is called the same everywhere in the
   app; conversely, different quantities must not be equated through similar-sounding
   percentage displays. "Model weight" and "certainty of the assessment" are the current
   negative example.

## 2. Rule assistant (`/ai-modus`)

**Current state (code, `frontend/app/ai-modus/page.tsx`, `backend/automation/ai_mode.py`):**

- The on/off switch is real: "on" builds a synthesized rule set and stores it, "off"
  deletes it again — devices are **not** returned, however; that stands so far only in a
  code comment, not in the UI.
- "Recreate rules" reliably calls `enable()` again on the server: deletes the old
  synthesized set and builds it anew — **repeated clicking is already safe
  (idempotent)**, but the UI says so nowhere; the user has to figure it out or try it.
- Feedback after the click is only a text somewhere on the page
  (e.g. "3 rules, active"), not on the button itself — easily overlooked, feels like
  "something probably happened".
- Warning notices such as "Without supply-air cooling the mode can counteract in only
  one direction" are technically correct but read like a deficiency/error. They are only
  a capability limit of the current hardware equipment — no error, no call to action.
- "Is everything ready?" shows "ready, N notices" — exactly this wording gave the user
  the impression "I still have to buy/set up something", although the system works
  normally.
- The separate automation wizard (`/automations`, a different code path from
  `/ai-modus`) has a **real bug**: "Create N rule(s)" creates new `Automation` rows on
  every click without preventing duplicates. Three clicks = three identical rule sets.
  That is not a wording problem but a missing idempotency safeguard in the backend
  (`POST /automation-wizard/{grow_id}/apply`).
- "Device X is controlled by N rules (…)" is the likely origin of the "in use
  controlled" the user did not understand — technically right, but without a
  translation of what it means for the user (risk: rules override each other).

**Target picture:** The complete page concept, the recommended new terminology, example
texts, handling of the notices and the separation of phase template and rule operation
are in [REGELBETRIEB_UX_KONZEPT.md](REGELBETRIEB_UX_KONZEPT.md).

- Button and result belong together visually: click → button shows loading state →
  result directly at/below the button, not just somewhere on the page.
- The text at the button itself says that it is safely repeatable, where that applies
  ("Rebuilds your rules — you can repeat it any time, replaces the old ones").
- Capability limits (no device for X) are shown **visually neutral** (info color, no
  red/warning symbol); real problems (safety limit violated, device offline) stay red.
- "Is everything ready?" becomes a neutral statement of state without a purchase
  undertone, e.g. "The rule assistant runs with the devices you have." instead of
  "ready, N notices".
- **Bug fix (not a text topic):** `automation-wizard/apply` needs an idempotency/dedupe
  safeguard (e.g. lock the button after the first click, or check server-side whether
  the same proposed rule already exists) before work on the wording continues.
- "is controlled by N rules" is translated into a consequence: "Two rules want to
  control the same device — that can lead to oscillation. Only one should be active."
  instead of the bare count.
- Check whether `/ai-modus` and `/automations` need to be two separate areas from the
  user's view at all (`UX_VISION.md` §15 already groups "guided automation", "advanced
  rules" and "AI rule operation" under a common "Automation" roof in "More") — the
  current split into two pages with similar but not identical function itself adds to
  the confusion.

## 3. Experience / learned effects (`/digital-twin`)

**Current state (code, `frontend/app/digital-twin/page.tsx`, `backend/ai/digital_twin.py`):**

- "Learn again now" has no visible before/after: click → the button text briefly
  changes to "Learning from the log …" → on success nothing recognizable happens
  visually (only a silent refresh of the table), on error an error message. The user
  cannot see whether anything changed or not.
- The "Environment" tab shows current sensor values without any explanation of what
  this information is for here (in addition to the measurement tiles on the overview) —
  in effect a duplication without added value at this place.
- The table "Learned effects" shows columns such as "Effect at +10 %", "Uncertainty",
  "Model weight" — pure technical language for which, per the feedback, there is no
  translation. The underlying "model weight" is exactly the same number that is called
  "Certainty of the assessment" on `/insights` — two names for one thing.
- The displayed "model weight" is a key figure of its own made from sample count and
  relative uncertainty. It is neither a probability of success nor the same calculation
  as the confidence of an insight. That both appear as a percentage creates a false
  equation.
- `UX_VISION.md` §28 already says explicitly: *"Do not expose raw confidence numbers
  by default unless they genuinely help. Prefer human interpretation."* — exactly that
  is entirely missing here; the page shows only raw numbers.

**Target picture:** The purpose of each current tab, the proposed plain-language
presentation and the limit found in the code of the currently unconnected adaptive
control are in [ERFAHRUNG_UX_KONZEPT.md](ERFAHRUNG_UX_KONZEPT.md).

- "Learn again now" gets a visible result directly at the button: e.g. "3 new findings"
  or "Nothing new — your grow behaves as expected" instead of a silent refresh.
- The "Environment" tab is either removed (redundancy with the overview) or gets a
  purpose of its own that differs from the overview (e.g. framed explicitly as "this is
  what the learning function currently sees as input") — otherwise out.
- "Learned effects" is translated into sentence form per `UX_VISION.md` §28 instead of
  number columns, e.g.: *"More exhaust lowers the temperature slightly. We have
  sufficient data for that."* instead of "Effect: −0.3 °C/10%, Uncertainty: ±0.1,
  Model weight: 62 %". The raw numbers can optionally stay behind "Details"
  (progressive disclosure, §23), not as the default view.
- "Model weight" (`/digital-twin`) and "Certainty of the assessment" (`/insights`) must
  not be treated as the same quantity. Both condense a data basis, but have different
  calculations and meanings. Experience needs understandable quality levels of its own;
  see the detail concept.
- Basic question before the detail work: Is this whole page meant for the normal target
  group, or is it an advanced/diagnostic tool? According to `UX_VISION.md` §15/§33,
  "learned effects/digital twin" is explicitly classified as an advanced automation
  feature (P2) — then the page may also deliberately be more compact and optional,
  instead of showing technical data equally prominently to every user.

## 4. Alarms — "mark as seen"

Good finding up front: this specific point is already solved. The button "Mark as seen"
(including the round shape the user found ugly) no longer exists since WP-372 — the
field `acknowledged_at` had no effect on anything anyway and was removed entirely
(backend, frontend, DB column). The feedback on this point referred to the state
*before* WP-372.

The principle remains important for the future: **do not build in any UI element
without an explained, actual effect** — that was exactly the error that led to the
"Mark as seen" button, and the test from section 1 would have prevented it.

## 5. Proposed approach

This document is a concept, not an implementation. Before anything is built:

1. One work package of its own per area (feature process from
   `CLAUDE.md` §3a: requirements → design texts/behavior concretely → implementation):
   - **WP-376 — Climate automation: understandable status and guidance.**
     Contains the information architecture from the detail concept as well as the
     server-side idempotency of `automation-wizard/apply`; the labeling alone cannot
     solve the duplicate error there.
   - **WP-377 — Experience/learned effects: plain language, correct effect and
     traceable learning state.** Section 3 and the detail concept.
   - No work package of its own for alarms (already done by WP-372).
2. The test from section 1 becomes, from now on, part of the Definition-of-Done check
   for every new UI element with an action (button, switch) or a displayed key figure —
   not only for these three areas.
