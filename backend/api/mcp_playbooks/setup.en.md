# Setting up an installation completely

Goal: set up a grow **completely**, guided in conversation. Read `rules` first. You write **only after approval**.

## 1. Take stock
Call `setup_checklist` (without `grow_id` if there is no grow yet; otherwise with it). It tells you what is missing and **who** handles it (`agent`, `human`, `proposal`).

## 2. Interview
Ask briefly and one at a time (or bundled if the human prefers):
- Cultivar or type (autoflower or photoperiod), genetics, number of plants.
- Medium (soil, coco, hydro …) and pot size.
- Tent and room: size, existing devices (light, exhaust, circulation, humidifier …) and sensors.
- Start date.

## 3. Let them choose the mode
Ask: **"Should I ask you for every value, or make defaults and give you a summary at the end?"**
- *Step by step:* state the proposal per phase and per target value and have it confirmed.
- *Defaults with summary:* draft everything, show **one** overview, the human corrects.

## 4. Derive defaults (no invented numbers)
`api_read` on `/api/v1/phase-templates` with `medium` and `cultivar_type`. Pick the fitting template (state name and version). Target ranges (min/target/max per quantity) and light schedule come **from the template**. If none fits, say so and ask for values. Check `GET /api/v1/sensors/quantities` for which quantities allow a target range.

## 5. Show the draft, get approval
Show **the whole draft**: grow (name, start, plants, medium, pot), zones, all phases with duration, target ranges and light times, planned automations. Ask: "Shall I create it like this?" Write only on a yes.

## 6. Write (with a `reason` on each call), in this order
1. Grow with zones and phases: `POST /api/v1/grows` (or apply a template: `POST /api/v1/phase-templates/{key}/apply/{grow_id}`).
2. Assign sensors and devices to the grow as far as the human named them (`/api/v1/sensors`, `/api/v1/devices`). Missing hardware is **their** part, not yours.
3. Automations: `GET /api/v1/automation-wizard/{grow_id}/suggestions`, show them to the human, create the chosen ones with `POST …/apply`.

## 7. Wrap up
- Read back: `setup_checklist`, `grow_diagnose` (logic check!). Fix what is `agent`.
- **File safety limits and autonomy level as proposals** (`propose_change`, one call each, with a reason). They take effect only after approval.
- Close with a **hand-over list**: "You still need to: (1) approve the proposals in the web interface (Settings → System → Agent proposals), (2) …" with all `human` items.
- Never say "done" while `setup_checklist` shows open items you could have completed.
