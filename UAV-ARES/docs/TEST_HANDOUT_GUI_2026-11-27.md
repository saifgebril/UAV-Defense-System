# GUI test handout (2026-11-27)

Scope: dashboard (`gui/`), measured in headless Chrome against a live 5 Hz feed of Yassin's real step-jump flight, plus a source review.
No project file was changed. Baseline: `python run_tests.py` -> ALL 6 SUITES PASSED (Node dashboard suite 22/22; it tests state logic only, not rendering).

## 1. Why it lags and loses zoom (measured)

| Measured | Result |
|---|---|
| Map zoom/pan survives a poll | **No. Reset after 1.0 s** |
| Incident search box | **Broken.** Typed "gps", kept "g", focus lost |
| Scroll position | Reset to top within 5 s |
| Window listeners added in 60 s | +67 mousemove, +67 mouseup, +67 resize, **0 removed** |
| After 1,800 renders (~30 min flight) | 1,806 of each; 115k JS listeners; 1,000 mouse moves = 2,027 ms |
| Render time | 4 ms (3 incidents); 33 ms (150 incidents, ~11k DOM nodes) |
| Canvas draw, 2,000-point track | 0.1 ms. **Not** the cause |

Root causes, by impact:
1. `src/ares_backend/gui_api.py:317` sends `seconds_since_heartbeat` (changes every poll). The "skip if unchanged" key in `gui/src/dashboard/state/dashboard_state.js:66` therefore never matches, so the **whole page is rebuilt every second**: map recreated, zoom/pan/scroll/focus lost.
2. `gui/.../airspace_map.js:144-168` adds window listeners that `destroy()` never removes. Each keeps a dead map plus a data copy alive, so the page slows down over a session.
3. Every `notify()` (including each keystroke) rebuilds everything with `innerHTML`.
4. Recent Activity and the details panel render every member event (up to 2,000 rows) each second.

## 2. Fix (smallest set; files `dashboard_state.js`, `views_manager.js`, `airspace_map.js`, then `recent_activity.js`, `incident_details.js`, `incidents_queue.js`)
1. Change key = incident ids + `last_updated_utc` + member counts + rounded position + link state. Never the heartbeat age. Clear the key after a local ack or decision (otherwise a rejected ack stays shown as ACKNOWLEDGED, GUI-2).
2. Keep ONE map instance. Add `map.update(state)` that only sets data and the readout. Render the Overview skeleton once per page entry, then update panels inside their containers.
3. `AbortController` for all map listeners; `abort()` in `destroy()`.
4. Cap activity and member-event lists to ~50 rows ("+N more").
5. Do not re-render the search toolbar; save and restore details-panel `scrollTop`.
6. Skip the deep JSON clones in `applySnapshot` (backend data is already a fresh object).

Verify: re-run the browser script (zoom holds for 2 min, listener count flat, renders/s near 0 when idle), then `python run_tests.py`.

## 3. Other GUI defects (source review; only the ones in section 1 were browser-measured)

| ID | Sev | Where | Problem | Fix |
|---|---|---|---|---|
| GUI-4 | High | `topbar.js:53`, `responsive.css:58` | Menu button never shown. At <=768 px (e.g. 200% zoom on a laptop) navigation is unreachable | show it in the media query |
| GUI-5 | High | `views_manager.js:65,156` | If the backend drops in live mode, demo "Simulate Critical" buttons appear and inject fake incidents; Refresh wipes data | hide when `state.remote` is set; Refresh via `applySnapshot` |
| GUI-13 | Med | `calculations.js:594` | Client regroups backend incidents; a second incident of the same rule can vanish | take backend incidents as-is |
| GUI-11 | Med | `incidents_queue.js:39` | `aria-live=assertive` banner re-inserted every second | update text only on change |
| GUI-12 | Med | `responsive.css:116` | Connection badge hidden at <=390 px: operator cannot see stale data | keep a status dot |
| GUI-16 | Low | `airspace_map.js:391,175,393` | `||` fallbacks: with no position the UAV is drawn at the demo location; heading 0 shown as 46.5 deg | `!= null` checks |
| GUI-17 | Low | `airspace_map.js:216` | Clicking the anomaly opens the wrong incident | match by rule or incident id |
| GUI-14/15 | Low | topbar, details, analytics | some backend strings unescaped; `risk.components.A` without `?.` | `escapeHtml`, `?.` |
| GUI-19 | Low | `airspace_map.js:225` | 60 fps redraw forever | redraw on change or ~10 fps |
| GUI-22/23 | Low | `live_data_source.js` | dead WebSocket code hard-coded to 127.0.0.1; ids not URL-encoded; POST has no timeout | delete or fix; `encodeURIComponent` |

Still open from the earlier audit (`FULL_CODE_AUDIT.md`): G-01 to G-06 (fixed Defense page, sparklines, photo tab, fixed labels), B-01 (a failed detector load is invisible on the dashboard).

## 4. Priority before Monday
1. Section 2 fixes 1-3 (lag, zoom, search, scroll, leak).
2. B-01: show detector and mission-impact loaded state on the dashboard.
3. G-01: label or hide the Defense page in live mode.
4. GUI-4 and GUI-5 if time.

## 5. Not verified
- Only Chrome was used; the VM uses Firefox.
- Pages Defense, Analytics, UAVs, Settings were reviewed from source, not driven.
- Behaviour on the VM's CPU and a real 30-minute flight (extrapolated from 1,800 simulated renders).
