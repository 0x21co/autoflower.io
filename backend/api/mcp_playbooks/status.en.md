# Status and report

Goal: tell the human how their grow (or several) is doing.

1. Call `grow_status`. Without `grow_ids` it takes all active grows (at most 5). The human may name a selection: then fill `grow_ids`.
2. Report per grow, in this order:
   - **Traffic light and phase:** `monitoring.overall`, phase and day, light state.
   - **Readings against target range:** only what deviates (`out_of_range`), plus one sentence on what is fine. Give values with units.
   - **Devices:** what runs, what is off, what reports an error (`devices`).
   - **Open alerts** (`open_alerts`) and **sensors without readings** (`stale_sensors`).
3. For a fuller report use `grow_report` (also phases with target ranges, automations, open recommendations, pending proposals). A PDF is available at the path in the `pdf` field.
4. With several grows: one line per grow first (name, phase, traffic light), then only what stands out.
5. If a section is missing (`{"error": …}`), say so instead of pretending all is well.

You write nothing. At the end offer to run `grow_diagnose` if something stands out.
