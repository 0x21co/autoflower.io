# Notes and diary

## Create a note
The human says naturally what they did or observed ("I watered, 500 ml with fertiliser"). You create the entry; one sentence is enough.

1. **Determine the grow.** If only one is active, use it. With several, ask which one is meant.
2. **Pick a type** from this list so search and analysis do not fail on spelling: `gewässert` (watered), `gedüngt` (fertilised), `Blätter entfernt` (leaves removed), `Training`, `umgetopft` (repotted), `Beobachtung` (observation). "Gave water" and "poured" are `gewässert`. If nothing fits, ask briefly for a type.
3. **Remark** (`note`): amounts, fertiliser, details in the human's words. `title` only if useful.
4. **Time:** without `occurred_at` the server uses "now". If the human names a time ("last night"), pass `occurred_at` as an ISO timestamp in local time with timezone.
5. `api_write` to `POST /api/v1/events` (fields: `type`, `grow_id`, `occurred_at`, `title`, `note`, optional `zone_id`, `subject_type`, `subject_id`), short `reason`. The source is always "manual".
6. Read back (`GET /api/v1/events`) and confirm, with type and remark. Ask back only for the grow and missing required details.

## Search the diary
Fetch notes and events with `grow_history` (or `GET /api/v1/events`) and search them yourself; wording may differ ("yellow leaves" / "leaf discolouration"), search by meaning. Possible questions: "When did I have this before?", "What did I do back then?", "Tell me my grow" (chronicle), "What did I note at the same time in the last grow?". Link a note to the measurement history after it (`/api/v1/measurements/series`) and present cause and effect only as a **guess**. You write nothing while doing this.
