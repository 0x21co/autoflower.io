# Finding errors in configuration and installation

Goal: find out why something is off (for example VPD too high) and what to do.

1. Call `grow_diagnose` with `grow_id`. It returns `findings` (named hints by severity) and `raw` (the raw answers of monitoring, logic check, target usage, AI preflight, sensors, device roles, safety limits, phases).
2. Go through the hints from **high** to **info**. Each has a `who` field: `agent` (you can fix it), `human` (hardware or assignment), `proposal` (file as a proposal).
3. For a deviation like "VPD too high" look for the **cause**, not only the symptom: read in `raw` which devices are responsible for that quantity (roles), whether a rule drives them (`target_usage`), whether the rule collides with safety limits or the light schedule (`consistency`), whether the sensor is current (`stale`). Separate **measured** from **assumed**.
4. For each finding state: what, why it matters, who can fix it, and the **next concrete step**. Do not state any number that is not in the data.
5. Offer changes you are allowed to make (target range, rule, light schedule) and wait for a yes. Safety limits and autonomy level only as `propose_change`.

Do not invent readings or causes. If the data is not enough, say which measurement is missing.
