# Grow Companion — UX review

As of 2026-09-04 · Branch: `ux/grow-companion-v1`

## Result

`npm run typecheck`, `npm run lint` and `npm run build` succeeded.
Fixed: duplicate translation keys, missing Suspense boundary during prerendering,
unconnected companion dictionary, hidden dashboard loading error,
initial-setup link, mobile language selection, safe-area spacing, selection of the newly created
grow, validation of the plant count and resumption after a partial onboarding failure.
Gallery and data-flow deep links now respect the area parameter.
Insights no longer reports missing or incomplete evaluations as a calm grow.
Existing backend and analysis implementations were not changed.

## Running preview

Local checkout: `/path/to/code/motherplant.io`.
The given local path `~/motherplant.io` contains media, not a repository.
Remote worktree: `app.motherplant.io:/home/<user>/code/grow-companion-ux`.
Docker project: `motherplant-ux`, own database and volumes, simulation mode.
The live checkout is at `/home/<user>/code/motherplant.io` and now uses
`ux/grow-companion-v1`. Update there with `sudo -n bash scripts/update.sh`.
The preview remains as a separate, detached worktree; main is not changed.

Preview via the configured SSH tunnel: http://localhost:13000
Backend of the test stack: http://localhost:18000
Reopen the tunnel:

```sh
ssh -N -L 13000:127.0.0.1:13000 -L 18000:127.0.0.1:18000 app.motherplant.io
```

Restart the stack (in the remote worktree):

```sh
sudo env POSTGRES_PORT=55432 MQTT_PORT=11883 MQTT_TLS_PORT=18884 MQTT_WS_PORT=19001 BACKEND_PORT=18000 FRONTEND_PORT=13000 docker compose -p motherplant-ux -f docker/docker-compose.yml up -d db mqtt backend frontend
```

## Browser check

| Priority | Checked |
| --- | --- |
| Grow Home | Desktop and mobile, seed grow, unknown measured values, timeline preview, selection change |
| Mobile navigation | Five destinations, 390 px and 320 px; no horizontal overflow at 320 px; language under More |
| Timeline Quick Add | Event with title and note saved and visible in the history |
| Insights | Empty data set, learning state, no false all-clear, English texts |
| Camera | Empty state, real stored test image, image strip, gallery deep link |
| Onboarding | All seven steps, invalid count blocked, grow created and selected afterwards |
| More | Existing functions linked, language switch German/English, data-flow deep link |

Test data lives exclusively in the separate development database: seed grow,
`UX-Onboarding-Test`, timeline test entry and a repo logo labelled `UX-Testbild`.
No browser console errors in the final retrieval.

## Limits and further findings

No real camera, hardware control or external AI was checked. The test data set contains
no long-term sensor measurement series; their technical evaluation was not retested.
The additional `scripts/i18n_check.py --strict`, which is not one of the three requested npm checks,
reports 37 orphaned entries in the older dictionary.
The checker does not yet know the separate companion dictionary; its report on
translation gaps is therefore incomplete. The browser-checked companion texts
now use the new dictionary via the central language provider.


## UX-014 — Ways back, image analysis and target ranges

Implemented on 2026-09-04 in the existing local repository.

- Detail pages get a visible way back and a page path. Links keep the originating
  area, nested ways back and tabs in the URL. The matching main navigation
  stays active. Direct entries get a sensible back target.
  Back targets are limited to known internal pages and limited in length.
- Camera loads only observations of the displayed image ID. Capture time and
  analysis time are visible separately. Missing evaluation, loading and error are
  explicit states. The analysis link opens exactly that image, even outside the
  most recently loaded gallery. A repeat analysis is triggered only on user action.
  Existing automatic backend flows were not changed.
- Gallery labels and image-analysis links are permanently visible, also on mobile.
- Target ranges have uniformly aligned phase rows, status and edit actions.
  One editor at a time, labelled minimum/target/maximum fields, units,
  validation, cancel and save message. Empty values remain undetermined; zero values
  and night values are preserved. Drafts are discarded when switching grows.
  Reopening directly shows the stored server response instead of old polling data.

### Verification

- `npm test`: typecheck, ESLint without warnings, Prettier and six regression tests green.
- `npm run build`: all 24 routes built successfully.
- Browser: Camera → gallery → selected image analysis → gallery → Camera, including
  reload and preservation of the gallery tab.
- Browser: older analysis plus newer capture in a separate simulation database:
  Camera correctly shows "not analysed yet", not the older analysis text.
- Target ranges checked visually at 1280, 390 and 320 pixels; no
  horizontal page overflow at 320 pixels. Invalid limits blocked, cancel discards the draft,
  successful save and immediate reopening checked. Test value afterwards
  reset to the original 24 °C.
- No real paid model call for this check. Analysis assignment
  additionally secured with isolated regression tests.
- The live update happens after the push from the actual live checkout via
  `scripts/update.sh`, including the regular backup and health check. Functional
  write tests stay in the simulation stack; the live view requires login.
- Backend and analysis functions remain fully intact. No merge to main.

The known translation audit (UX-013) remains a separate work package.


## UX-015 — Check of the morning of 2026-09-04

- `/bildanalyse` opens the image evaluation directly, regardless of the remembered AI tab.
  Camera, gallery and More link there; existing AI area links remain valid.
  The image components are shared, the evaluation logic is preserved.
- Insights replaces the blanket learning state and the unsubstantiated check marks with current
  measurement series/status plus concrete prerequisites. Backend checked: active grows every
  600 seconds; rate comparison at least 32 occupied hourly intervals in seven days,
  sensor comparison at least two sensors with five valid measurements in one hour,
  night humidity light schedule plus three evaluable nights in ten days. Recommendations from
  autonomy level 2; device effect needs actions. No detection was changed.
- The audit explains its actual scope: device actions, not raw measurements.
  The empty state points to the climate history and timeline; effect hint only when there are entries.
- Target ranges: phase selection plus one directly editable form. No scattered
  edit buttons. Current phase as default, draft protection on phase change,
  save/cancel, clear units also for night values, consistent inputs.
- Typecheck, lint, formatting, seven regression tests and production build checked.
  Browser QA: previous chat → Camera → image analysis, exact capture; editor at
  1280/320px, phase change, save, validation focus, cancel. Test value in isolated
  simulation restored. No paid AI query triggered.
- Further work in the existing local repo, push only the UX branch, live update via
  `scripts/update.sh` in the existing server checkout. main unchanged.


The screenshot shown by the user contains the old list editor. Both server
checkouts were at `5c87f7f` at the start; the live container actually mounts
`/home/<user>/code/motherplant.io/frontend`. The exact origin of the old screenshot
is therefore not established. The new editor was checked by freshly opening the preview.
Reload live pages after the update so that already loaded client code is replaced.

The evaluation conditions named in the UI come from `backend/api/main.py`,
`backend/ai/insights.py`, `backend/ai/night_humidity.py` and
`backend/ai/recommendations.py`. A missing insight means neither automatically
"too little data" nor "grow unremarkable". Therefore no learning progress is invented.
The live write check remains excluded because of the required login;
editor write tests use exclusively the separate simulation database.


## 2026-09-04 — UX-016: AI chat and direct example questions

Insights explicitly names the AI assistant. `/assistant` is a chat page of its own
instead of a redirect to the most recently remembered AI tab. All question links from Insights
lead there; the existing AI page keeps using the same chat component.
Example questions are sent directly in the current grow. A one-time handover in
sessionStorage prevents repetition through reload or React Strict Mode and keeps
the question text out of the URL. A different grow ID and invalid handovers are discarded.

Typecheck, ESLint, formatting, eight regression tests and build green. In the browser:
Insights example question visible as a chat message plus structured answer; way back
to Insights preserved. Backend and image analysis unchanged. Push/update exclusively
on `ux/grow-companion-v1`, no merge to main.

## 2026-09-04 — UX-018: Classify first insights using the real measurement history

Under "Noch keine aktuellen Hinweise" there are now grow age, time since the first
valid measurement, occupied hourly intervals and a conditional earliest evaluation time.
The new read-only API `/insights/readiness` counts the same valid hourly buckets
as the rate comparison. Missing or outdated data yield no invented date.
The projection assumes gap-free new hours and accounts for measurements dropping out of the
seven-day window. Evaluability does not promise an anomaly.
For night humidity, real evaluable nights are counted with the existing analysis function;
a missing light schedule and the nights still needed are visible.

Target ranges also have their own address `/zielbereiche` and a clear
entry under More. There the shared phase form is directly reachable; the
existing embedding under Settings remains compatible. The live checkout and
container mount were checked; a deviating old view could not be reproduced.

Validation: frontend typecheck, ESLint, formatting, eight regression tests and build
green; six backend tests for empty state, partial history, outdated data, sufficient
data, rolling windows and API including unknown grow green. Ruff green.
Browser: real empty history under Insights, direct More→target ranges entry.
Push and regular live update only on the UX branch, main remains unchanged.

## 2026-09-04 — UX-020: Fixed duplicate React keys in Insights

The two static components InsightProgress and InsightAvailability had
the same grow ID as key. These unnecessary child keys are removed; the existing
key on the shared InsightsContent resets the state on grow change.
Both reported errors had the same cause. No analysis function removed.

Typecheck, ESLint, formatting, eight regression tests and production build green.
Browser check in the running preview: both areas without current hints,
switch #001 → #002 → #001 with matching data; Next.js dev tools without an issue entry.
The earlier browser check had missed the key warning; static checks do not catch
such React runtime warnings. Deployment via the regular update script
on ux/grow-companion-v1; main remains unchanged.

## 2026-09-04 — UX-021: Complete grow deletion and sensor reuse

Under More → Manage grows, completed/aborted grows can be deleted completely after
entering their name. The dialog shows the affected records.
The admin API also removes FK-less history (audit, alarms, raw/computed values,
device history), image analyses and the six Timescale materializations. Real files
are removed after the database commit; a persistent job retries
failed file deletions in the background and after restarts.
Sensors/cameras/devices are kept, deactivated, without grow/zone assignment;
running devices block the deletion, without a direct hardware switching path.
Under Hardware, an unassigned sensor can be selected and assigned to the new grow;
IDs, node connection and calibration stay the same.

Validation: 76 backend tests green; six new deletion tests additionally green with actually
compressed raw data and aggregates. Typecheck, lint, formatting, eight
frontend regression tests and build green. Browser: name protection, deletion success,
sensor adoption, grow completion and mobile display at 390px checked.
Only own preview test data used and removed afterwards. An interrupted
SSH tunnel was restored. The additional mypy run was terminated by the system
with exit 137; no successful check is claimed for it.
Details, technical limits and operating procedure: [GROW-DELETION.md](GROW-DELETION.md).


---

## Technical review after the rebuild (2026-09-04)

`main..ux/grow-companion-v1` was read as a whole. Nine corrections, reasons in the
JOURNAL entry of the same day. The order is by operational impact:

| Finding | Effect | Fixed in |
| --- | --- | --- |
| Grow assistant always wrote the operating mode | A second grow switched off the device control of the **installation**, all grows to autonomy 0 | `app/start/page.tsx` |
| "I don't know" produced a grow without phases | No target ranges, no alarms — cannot be added later in the interface | `app/start/page.tsx` |
| `crypto.randomUUID()` in the example questions | Throws outside `localhost`/HTTPS; button without function on the home network | `lib/assistant-entry.ts` |
| Second dictionary unchecked | 26 silent duplicates, 24 orphans, new texts counted as untranslated | `lib/i18n.tsx`, `scripts/i18n_check.py` |
| `/ki` duplicates `/assistant` + `/bildanalyse` | Two ways to the same thing, one of them unmaintained | Page removed, no redirect |
| Image-evaluation wait loop without abort | Up to two minutes of requests after leaving the page | `components/ImageAnalysis.tsx` |
| `Promise.all` for three measurement series | One missing series blocks the climate preview permanently | `app/page.tsx` |
| `/insights/readiness` without response model, queried every minute | No OpenAPI schema; expensive query 60 times per hour | `api/v1/insights.py`, `components/InsightProgress.tsx` |
| Camera loaded 120 records for twelve images | Unnecessary load on the hub | `app/camera/page.tsx` |

**Not fixed, noted as a package of its own:** WP-151 — there is no preview endpoint
for images. The Camera start page and gallery deliver originals, even for previews
120 pixels wide.

**Not checked:** browser. This session read and corrected; the checklist above
comes from UX-012 to UX-018 and was not repeated after these changes.
