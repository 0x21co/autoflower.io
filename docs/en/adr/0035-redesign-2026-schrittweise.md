# ADR-0035 — Redesign 2026 is adopted step by step into the existing interface

Status: adopted (2026-09-29, user order "implement the new design proposal")

## Decision
- The mock-up (`docs/design/redesign-2026/`) is the target specification. Implementation is **in slices**,
  each slice a WP of its own, the app stays runnable after each slice.
- **Tokens first:** Nachtwald colors and fonts replace the values of the existing variables in
  `frontend/app/globals.css` (names stay). This changes the look of all pages without
  components having to be rebuilt.
- **Component base (CLAUDE.md 3b) remains valid:** `Form.tsx`, `DeviceForm.tsx`, `device-overview-*`
  are not silently replaced but redesigned per slice and then reused.
- Fonts via `next/font` (loaded at build time, local at runtime, Local First).
- Not adopted as long as not proven on the real system: invented rules of the mock-up
  (pause of the automation after manual switching, "confirmed by the device", pH/EC fields).

## Order
WP-527 tokens/fonts · WP-565 Graphit color scheme (ADR-0039) · WP-528 navigation + command palette · WP-529 Today · WP-530 devices master-detail ·
WP-531 history · WP-532 entry drawer.
