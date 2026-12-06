# Redesign 2026 — interactive draft (mock-up only)

> The mock-up files themselves (`mockup/`, `varianten/*.html`) are prototypes with German
> sample data and are **not** translated; they stay in
> [`docs/design/redesign-2026/`](../../../design/redesign-2026/).

As of: 2026-09-29 · WP-525 · Status: **draft, not implemented in the application**

This folder holds the high-fidelity draft for a redesign of the interface.
It is a **standalone prototype with sample data**. It calls no API, has no login and no
business logic and is completely separate from `frontend/`.

> **Rule:** Design work on the redesign takes place only in this folder. `frontend/` is
> touched only when a work package of its own orders it (WP-526 ff.). Until then CLAUDE.md
> section 3b continues to apply to the production interface.

## Entry for a new session (human or AI)

1. Read this file.
2. `KONZEPT.md` — analysis, information architecture, UX decisions, open questions.
3. `DESIGNSYSTEM.md` — colors, type, grid, components with class names.
4. `ZUSTAENDE.md` — all simulated states and how to trigger them.
5. Only then open `mockup/`.

## Where the truth lies

| What | Place |
|---|---|
| Source of the draft | `mockup/` in this repo (versioned) |
| Viewing and clicking through | Claude Design artifact https://claude.ai/artifact/LdVhFGrJYuNHMMJNZ7aspR (private, only for Thomas; share via the Share menu) |
| Design tokens and component CSS | `mockup/mp.css` |
| Prototype logic and sample data | `mockup/Main.dc.html` (script part at the bottom) |

The artifact is a **copy** of `mockup/`. If it differs, after consulting the user the
newer version applies; afterwards align both again. Whoever changes the artifact (e.g.
directly in the canvas editor) then transfers the files to `mockup/` and commits.

## Structure of `mockup/`

The files are written in the "Design Component" format (`.dc.html`) of the Claude Design
canvas: HTML with `{{placeholders}}`, `<sc-if>`, `<sc-for>` and a class
`Component extends DCLogic` whose `renderVals()` delivers all values and handlers.
Outside the canvas they do not run directly in the browser (the runtime `support.js` is
provided by the canvas). Reading and editing works with any editor.

| File | Content |
|---|---|
| `Main.dc.html` | **The whole prototype.** One component that presents itself as desktop, tablet or smartphone via the property `device` (`desktop`/`tablet`/`phone`). Contains navigation, all pages, command palette, form, feedback and the sample data (`GROWS`, `QUANTS`, `DEVICES`, `EVENTS`, `MEHR`). |
| `Desktop*.dc.html`, `Tablet*.dc.html`, `Phone*.dc.html` | Thin wrappers: include `Main` via `<dc-import>` with a start view (`start`, `start-quant`, `start-dev`, `start-detail`, `start-log`). No logic of their own. |
| `Designsystem.dc.html` | Static overview of the design system. |
| `Konzept.dc.html` | Information architecture, core flows, state matrix as a board. |
| `mp.css` | All tokens (`.mp` light, `.mp.dark` dark) and component classes; layout variants via `.lay-tablet` / `.lay-phone`. |
| `canvas.json` | Arrangement of the boards on the canvas. |

**The default color scheme is dark ("Nachtwald")** — by user decision of 2026-09-29.
Technically: `dark` defaults to `true` in all boards; the light variant "Kalk" is
equivalent and reachable via the switch. The token blocks in `mp.css` are still called
`.mp` (light) and `.mp.dark` (dark) — when implementing, dark should become the base.

## Changing the draft — how

1. Edit the file in `mockup/`. New page or state → in `Main.dc.html`
   (search the markup section with `<!-- ═════ NAME ═════ -->`, values in `renderVals()`).
2. Format rules that otherwise fail silently: placeholders are paths only (`{{a.b}}`), no
   expressions; everything computed in `renderVals()`; close every element, quote
   attributes; no `<sc-for>` in `<table>`/`<svg>` (hence tables as CSS grid).
3. Publish to the artifact (Claude: Artifact tool with the `url` above, `root` = the folder
   that contains `project/`; files under `project/…`). Other tools: hand the file to Thomas.
4. Update `KONZEPT.md`/`ZUSTAENDE.md`/`DESIGNSYSTEM.md`, commit, push.

## Not in the draft

Template editor, rules, nodes, sensor assignment, backup, creating devices/grows,
login, multilingual support (`<T>`/`t()`), real camera images. In the prototype these
entries report "not worked out".
