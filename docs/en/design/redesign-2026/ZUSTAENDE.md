# Redesign 2026 — simulated states and interactions

As of: 2026-09-29. "Tweak" = property of the board in the canvas (Tweaks area) or
prop of `Main` (`demoState`, `saveFails`, `dark`, `device`, `start`).

| State | Where | How to trigger | Implementation in `Main.dc.html` |
|---|---|---|---|
| Loading (placeholder) | every page | every page change (380 ms); tweak `demoState = Laden` holds it | `loadMode`, `go()` |
| Loading more | History | "Load more" → 600 ms, +25 entries | `loadMore`, `evMore` |
| Empty / first setup | Today, Climate, Camera, Devices, History | `demoState = Leer` | `emptyMode`, `sHeuteEmpty`, `devEmptyAll`, `evEmptyAll` |
| No hits | History, Devices, More, palette | Search term without a hit (e.g. "Heizung" in History) | `evNoHits`, `devNoHits`, `mehrNoHits`, `palEmpty` |
| Connection error | global | `demoState = Fehler` → bar, values "stale", switching locked; "Reconnect" restores after 1.2 s | `errMode`, `reconnect()` |
| Device faulty | Circulation right | always: state unknown, switch locked, reason, "Check node" | `dv.hasLock` |
| Input error | Log | Amount empty or > 20 L, pH ∉ 3–9, EC ∉ 0–5, note empty for care/note | `saveLog()`, `ferr` |
| Save error | Log | `saveFails = true`: first attempt fails, inputs stay, second succeeds | `failedOnce` |
| Sending | Switching, output, image | Spinner 0.8–1.1 s until "confirmed" | `pending`, `capturing` |
| Success | everywhere with an action | Feedback at the bottom with "Undo" / "View in history"; new entry lights up | `notify()`, `newId` |
| Automation explained | Climate detail (humidity, VPD), device detail | Banner with rule name and measurement | `QEXPLAIN`, `dv.auto` |
| View change | History, Climate | Timeline/table; time range 24 h / 7 d / 30 d | `evView`, `range` |
| Grow change | Header | Tent North ↔ Tent South | `growList` |
| Open/close detail | Climate, Devices | Desktop/tablet: on the right; smartphone: page of its own with back | `phoneDetail` |
| Keyboard | everything | Ctrl+K, ↑ ↓ ↵ in the palette, Esc closes overlays, visible focus | `onKey`, `palKey` |
| Reduced motion | everything | System setting → animations off | `mp.css` `prefers-reduced-motion` |
| Light/dark | everything | Switch in the bar or palette; default dark | `dark` |
| Responsive | everything | Board variants or tweak `device` | `.lay-tablet`, `.lay-phone` |
