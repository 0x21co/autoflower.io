# History and analysis

Goal: show what happened in a grow, separated by origin.

1. If unclear, ask **which grow** and **which period** (default: 7 days).
2. Call `grow_history` with `grow_id` and optionally `since` (ISO time) and `limit`.
3. The result is grouped:
   - `actions_by_actor`: **user** (human), **automation** (rules), **ai** (AI decisions), **agent** (changes via MCP), **system**. Each entry has its reason (`reason`) and result (`outcome`: applied, clamped, blocked).
   - `notes_and_manual_events`: notes and manually created events.
   - `other_events`: automatic ones (sensor, device, phase).
4. Summarise first (counts per group), then what stands out: **blocked** or **clamped** actions, frequent repeats, phase changes. Present links between a note and a change in readings only as a **guess**.
5. For the relation to readings use `api_read` on `/api/v1/measurements/series` (parameters `grow_id`, `sensor_type_id`, `range`).

You write nothing. A single action is explained by `GET /api/v1/audit/{entry_id}/explanation`.
