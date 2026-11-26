# Full code audit

Date: 2026-11-27. Workspace: `D:\VMware WorkStation\VM_shared_Folder\UAV_Project\UAV-ARES`.
Auditor stance: existing documents were treated as claims to verify, including this project's own earlier reports.
No application logic, vendored file, threshold or test was changed. Only documentation was corrected where a claim was factually wrong (section 9).

## 1. Scope and method

| Activity | Done this session? |
|---|---|
| Read the source of the detector (`detection.py` rule logic and `SchemaAdapter`), mission impact (all 3 modules), backend adapters, pipeline, store, tailer, API app, GUI adapter, launcher, test runner | Yes |
| Read the monitor's telemetry feed (`feed.py` message handling), alert module header, monitor function map | Yes (targeted; the monitor's 145 tests were run, its 655-line `monitor.py` was not read line by line) |
| Read the dashboard's overview, UAVs, Defense, Analytics pages, summary cards, top bar, incident details (placeholders), state (operator, snapshot, remote hook) | Yes (targeted; `calculations.js` and `demo_fixtures.js` only where relevant) |
| Ran every test suite from a clean state (compiled caches removed) | Yes |
| Wrote and ran 12 experiments against the real code (section 7), saved in `docs/audit_repro/` | Yes |
| Compared the 31 vendored files byte-for-byte with the GitHub archives of the documented commits | Yes |
| Drove the live dashboard in a real browser (DevTools protocol): selected a warning, clicked Acknowledge, clicked Approve, read back the backend and the audit log | Yes |
| ArduPilot SITL, VMware networking, real aircraft | **No (out of scope by instruction)** |
| Real-process restart persistence, link-loss replay, the four real-flight scenarios on screen | Verified in earlier sessions. The four real-flight scenarios and their commands were re-run this session; the real-process restart was **not** repeated (it is covered by an automated test that was run) |

Inventory (own code, line counts from the file system): backend about 1,650 lines in `src/ares_backend/`; monitor about 3,300 in `src/course_monitor/`; dashboard about 4,560 JavaScript lines
(559 of them demo fixtures); tests about 4,500 lines; vendored teammate code 31 files.

## 2. Files and modules inspected

| Area | Files |
|---|---|
| Launch and test | `main.py`, `run_tests.py`, `requirements.txt`, `configs/backend.yaml`, `examples/*.yaml` |
| Monitor | `src/course_monitor/{feed,alerts,telemetry,sources,monitor}.py` |
| Backend | `src/ares_backend/{adapters,pipeline,store,tail,app,config,gui_api,demo,dashboard}.py` |
| Detector (vendored) | `vendor/ares_anomaly_detector/src/{detection,alert_generator}.py`, `thresholds/plane.yaml`, `tests/test_detector.py` |
| Mission impact (vendored) | `vendor/mission_impact/src/shared/mission_impact/{impact,geo,waypoints}.py` |
| Dashboard | `gui/src/dashboard/{app.js, components/*.js, state/dashboard_state.js, data/live_data_source.js}` |
| Documents | `README.md`, `docs/{PROJECT_CONTEXT,ENGINEERING_COMPLETION_REPORT,DETECTION_ENGINE_INVESTIGATION}.md`, `vendor/VENDOR.md`, `integration-notes/*` |

## 3. Architecture trace (what happens, where, in order)

| # | Transition | File : function | Input | Output | Assumption or limit |
|---|---|---|---|---|---|
| 1 | Telemetry source to monitor | `course_monitor/sources.py`: `MavlinkSource` (UDP) or `ReplaySource` (.tlog) | MAVLink messages | message stream | live uses a real clock, replay a virtual clock |
| 2 | Message to record | `feed.py`: `TelemetryFeed.update()` / `build_record()` | HEARTBEAT, GPS_RAW_INT, VFR_HUD, GLOBAL_POSITION_INT, MISSION_CURRENT, NAV_CONTROLLER_OUTPUT | one flat dict per GLOBAL_POSITION_INT | needs heartbeat, GPS and VFR seen first; carries the **latest** raw GPS values forward with `raw_gps_age_s`; no ATTITUDE, no barometer |
| 3 | Monitor rules | `monitor.py`: `CourseMonitor._evaluate/_emit_alerts`, `alerts.py` | records and message timing | M1 to M4 alert events | M1 to M3 optionally suppressed while disarmed; repeat every 30 s |
| 4 | Feed files | `feed.py`/`alerts.py` writers | records, events | `telemetry_feed_*.jsonl`, `alerts_*.jsonl` | the folder is the only link between monitor and backend |
| 5 | Tail | `ares_backend/tail.py`: `JsonlTailer.poll` | newest matching file | list of dicts, `new_file` flag | whole lines only; bad lines counted and skipped |
| 6 | Pipeline cycle | `pipeline.py`: `Pipeline.step` | tailed records and events | store updates | a new telemetry file resets the store and detector |
| 7 | Detector | `adapters.py`: `DetectorAdapter.process` calling vendored `AnomalyDetector.process_frame` | one record | alert dicts (R1 to R7), re-stamped with the record's time | exceptions are caught and counted (`frame_errors`), not surfaced to the operator |
| 8 | Mission impact | `adapters.py`: `ImpactAdapter.enrich` calling `assess_mission_impact` | alert plus waypoints plus last known position | `affected_waypoint`, `impact` | computed once per alert id, reused for repeats and resolution; keyword-based typing |
| 9 | State | `store.py`: `StateStore.add_event/set_telemetry` | events, records | telemetry, track, events (cap 2,000), episodes (cap 500) | in memory only |
| 10 | GUI adapter | `gui_api.py`: `GuiAdapter.incidents/vehicle_state/map_data/snapshot` | store | dashboard incident objects, vehicle state, map data, risk | groups by rule id; risk formula copied from the dashboard |
| 11 | API | `app.py` and `gui_api.register_gui_routes` | HTTP | `/api/v1/snapshot`, acknowledge, decision, plus the older `/api/*` and `/ws` | no authentication |
| 12 | Dashboard | `gui/src/dashboard/app.js`: poll every 1 s, `DashboardState.applySnapshot` | snapshot | rendered panels | re-renders only when the snapshot changes |
| 13 | Operator action | `incident_details.js` / `incidents_queue.js` to `DashboardState.acknowledgeWarning/decideRecommendation` to `LiveDataSource` POST | click | backend request | local update first, backend reconciles on the next poll |
| 14 | Audit | `gui_api.py`: `OperatorLog.append` | action | line in `results/ops/operator_actions.jsonl` | append-only text file; replayed on restart |

## 4. Verification of the previous integration claims

| Claim | Verdict | Evidence |
|---|---|---|
| Detector and mission impact load by default | **Verified** | `python main.py` with no options: `/api/status` showed `loaded: true` for both, no error |
| Vendored source equals the documented commits and checksums | **Verified** | 31 of 31 files byte-identical to the archives of `90e4f43` and `ec83508` (archive root folder names carry the full hashes); `SHA256SUMS.txt` check passes in `run_tests.py` |
| No hidden fallback silently disables detection | **Partly false** | A failed load keeps the backend running, logs an ERROR and sets `/api/status`, **but the startup banner still prints "detector: enabled" and the dashboard shows nothing** (B-01). Per-frame exceptions are only counted (D-01). Unknown GPS health defaults to healthy (D-02) |
| Timestamp fix works in replay and does not corrupt live timestamps | **Replay verified, live reasoned** | Replay: 2 tests fail when the fix is removed (mutation-checked in the previous session) and pass now. Live: the feed's timestamp is pymavlink's receive time (`feed.py:_stamp`, `msg._timestamp`), the same clock family as the monitor's own alerts, so re-stamping an alert with its record's time is consistent. Not verified with live telemetry |
| R7 limitation accurately reported | **Verified** | the monitor source never mentions ATTITUDE, roll or pitch; the feed has no such fields; `detector.input_gaps` reports it (tested). Gap: the dashboard does not show it |
| R4 altitude proxy accurately documented | **Verified** | the detector's alias list falls back from `baro_alt` to `alt_msl`; README and `input_gaps` say so. The R4 alerts on my synthetic recordings are a fixture artefact (recording helper hardcodes GPS altitude 50 m and fused altitude 100 m) |
| M3 and R3 duplicate reporting | **Verified** | real replay with fix=1, sats=3 for 20 s produced both `R3_GPS_HEALTH` and `M3_GPS_INVALID_FIX` incidents, both CRITICAL |
| Incident resolution removes active risk | **Verified** | tests (`test_resolved_incidents_keep_no_active_risk`) and replays: resolved incidents show A = 0.1, P = 0, no safety floor, level LOW. Caveat: the score is not exactly 0 (0.03), by the formula |
| Acknowledgements and decisions persist | **Verified by tests; real restart not repeated** | `test_acknowledge_in_the_middle_of_a_real_attack_survives_a_restart` and `test_audit_log_restores_acknowledgement_after_restart` pass. New this session: a real browser click on Acknowledge and Approve produced `ACKNOWLEDGED`, `APPROVED` and two audit lines |
| Dashboard shows real backend evidence and impact | **Verified for incidents; false for several other panels** | evidence, impact sentence, risk, map, flight status come from the backend. The Defense page, sparklines, Analytics default, parts of the UAVs page and the photo panel are fixed content (G-01 to G-06) |
| The test runner runs all reported suites and fails on failure | **Verified** | it runs 5 suites plus the checksum check; with a deliberately failing suite substituted in memory it printed `SOME SUITES FAILED` and exit code 1. Caveat: if Node is missing it prints a note and still exits 0 (T-02) |

## 5. Confirmed defects

Severity reflects impact on a security-monitoring tool. "Reproduced" means I ran it. No Critical defect was found in the paths I exercised.

### High

| ID | Where | What is wrong | Evidence | Recommended correction |
|---|---|---|---|---|
| B-01 | `main.py: main()` banner; `gui_api.py: GuiAdapter.snapshot`; `gui` top bar | If the detector or mission impact fails to load, the console banner still says "detector: enabled", the dashboard gives no sign, and it keeps showing "LIVE TELEMETRY" with no incidents. A monitoring tool can silently run blind. The failure is visible only in `/api/status` and the log | Reproduced: `main.py --detector-src <missing>`: banner "enabled", status `loaded: false`, snapshot has no detector field | Print the loaded state, add `detector`/`impact` status (and `input_gaps`) to the snapshot, show a banner in the dashboard when `loaded` is false |
| G-01 | `gui/.../components/views_manager.js: renderDefense` (lines 299-362) | The Defense page shows a fixed table "Deterministic Rule Set R01-R16", every row "Active", and cards claiming an onboard arbiter ("Autonomous RTL Single Gate"), "ArduPilot Failsafe Coexistence: Precedence Preserved". None of this exists in UAV-ARES. The IDs also collide with the detector's R1 to R7 (GUI R02 = heartbeat lost, detector R2 = speed delta; GUI R10 = position jump, detector has no R10) | read from source; the page is static HTML | Hide the page in live mode or label it "design specification, not implemented"; at least say which rules are really running |

### Medium

| ID | Where | What is wrong | Evidence | Correction |
|---|---|---|---|---|
| D-01 | vendored `detection.py: SchemaAdapter.extract_float`, `process_frame` (lines 62-72, 142-148); `adapters.py: DetectorAdapter.process` | A record with a null position or time field raises `KeyError` on every frame, so **no rule fires, including R3 (GPS health)**. The adapter swallows it (`frame_errors`, first 3 logged) | Reproduced: 48 of 48 frames rejected, no alerts (`audit1`). Whether the live monitor can produce null positions is unverified (the monitor needs GPS_RAW_INT and GLOBAL_POSITION_INT before it writes a record) | Surface `frame_errors` on the dashboard (B-01); ask Yassin whether null positions should be handled |
| D-02 | vendored `detection.py: process_frame` | Unknown GPS health is treated as healthy: missing fix type defaults to 3, satellites to 10, EPH to 1.0. The monitor writes null for "unknown" (FR-04) | Reproduced: fix=None, sats=None gives no R3 alert (`audit1`) | Ask Yassin; or have the adapter report unknown GPS health as a gap |
| D-03 | vendored `detection.py` R1/R5/R6 with `feed.py: GPS_RAW_INT` handling | If the autopilot reports raw GPS as (0, 0) when it has no fix, the detector raises CRITICAL R1, R5, R6 ("suspected GPS spoofing") alongside R3. The monitor converts only the "unknown" sentinels of speed, course and EPH, not a 0/0 position | Behaviour reproduced with raw (0,0): R1, R3, R5, R6 CRITICAL (`audit1`). **Whether ArduPilot sends 0/0 is unverified** (needs SITL) | Test on SITL; if it does, make the monitor write null for no-fix positions and have the detector skip them |
| D-04 | `feed.py` carries the last raw GPS; vendored detector ignores `raw_gps_age_s` | When GPS_RAW_INT stops updating, the stale raw position is compared with the moving fused one: CRITICAL R5 (13.8 s) and R6 (14.2 s) "GPS spoofing detected" for what is a GPS dropout. R3 stays silent because fix and satellites are frozen at their last good values | Reproduced (`audit4`). The monitor's own M2 (stale GPS) also fires in that case | Decide the attribution policy with Yassin and Tamer (invalidate raw GPS fields in the feed when older than a limit) |
| B-02 | `gui_api.py: iso()`, `GuiAdapter.incidents()` | One event with a NaN (or absurd) timestamp makes `/api/v1/snapshot` return HTTP 500 for every client until the state is reset. The older `/api/alerts` keeps working | Reproduced (`audit2` E3) | Validate timestamps on ingest in `Pipeline._handle_alert` and in `iso()` |
| B-03 | `pipeline.py: step`, `store.py: add_event`, `tail.py: poll` | A malformed event that raises inside `add_event` (reproduced with an unhashable severity on a repeat event) aborts the whole cycle. The tailer has already advanced its offset, so the **following alerts in that batch are permanently lost** (here a CRITICAL link loss), and the store is left half-updated | Reproduced (`audit3`). Not every kind of malformed input does this (a first event with the same bad severity did not) | Wrap each event in its own try/except in `Pipeline.step`, count and log rejects |
| B-04 | `store.py: StateStore.reset` (`deque(maxlen=max_alerts*4)`), `gui_api.py: incidents` | Events are capped at 2,000. A long incident loses its TRIGGERED event and early history: `first_detected_utc` and member events become wrong. The full list is also sent on every 1 s poll (386 KB for one long incident) | Reproduced: 2,501 events in, 2,000 kept, start time shifted by 25 minutes (`audit2` E5) | Keep per-incident first/last timestamps and a capped recent-event list, send only recent events |
| B-05 | `app.py: reset` (`POST /api/reset`) | Any web page the operator visits can trigger a reset: the server accepts a request carrying a foreign `Origin` and clears the dashboard state. (Acknowledge and decision are **not** exposed this way: a `text/plain` body is rejected with 422, and JSON bodies need a CORS preflight that the shipped config refuses) | Reproduced for reset (`audit2` E4) | Require a header that browsers cannot send cross-site, or a token, on state-changing routes; check `Origin` |
| B-06 | `gui/.../state/dashboard_state.js:26`, `gui_api.py: OperatorLog` | Every dashboard action is recorded as `operator_alpha` (hardcoded default). The audit log is a plain text file: not signed, not hash-chained, so it cannot prove who did what | seen in every audit line; file format | Add a login or at least an operator name prompt; hash-chain the log entries |
| I-01 | vendored `impact.py: classify`, `_TEMPLATES` with `adapters.py: RULE_TYPE_HINT` | R2, R4, R7 get the generic sentence ("Alert may affect the mission near ..."). R6 (slow drift) gets the "position may be spoofed" jump sentence. The link-loss sentence says "lost **after** WP" but the module only knows the **nearest** waypoint, which may be ahead | read from source; R4 sentence seen on screen | Extend the hints or have the module classify by rule id (SRS FR-36); fix the wording |
| G-02 | `summary_cards.js:39-42, 58` | The sparklines are drawn from hardcoded history arrays (`[2,3,5,8,10,total]`, `[0,0,0,1,0,critical]` ...); only the last point is real. "↑ +0" is fixed text | read from source | Remove or compute from real timestamps |
| G-03 | `views_manager.js: renderAnalytics` (365-372) | With no incident selected, the Analytics page shows an invented risk (score 0.445 MEDIUM, S 0.35, P 0.72) as if real | read from source | Show "no incident selected" |
| G-04 | `views_manager.js: renderUAVs` (251-269), `topbar.js:31-32` | "Vehicles reporting 1/1", "Airframe: ArduPlane SITL" and "Port: UDP 14550" are fixed; missing mode shows "AUTO" and missing link shows "HEALTHY"; the top bar shows a 0.4 s heartbeat when there is no data | read from source | Use `--` when unknown |
| G-05 | `incident_details.js:57, 71, 220, 237` | Every incident's "Photo Record" tab shows a simulated camera graphic ("PLANNED TARGET", "Sens: EO/IR Sim", "Simulated Photo Record (SC11)") that has nothing to do with the incident | seen in screenshots | Hide the tab when there is no photo evidence |

### Low

| ID | Where | What | Evidence | Correction |
|---|---|---|---|---|
| D-05 | vendored `detection.py` | A NaN timestamp produces no alerts and no error | reproduced (`audit1`) | report as a frame error |
| B-07 | `gui_api.py: incidents` | The risk score's link term applies only to the link-loss incident itself; other incidents' risk ignores an outage | reproduced (`audit2` E6) | use the vehicle's link state |
| B-08 | `main.py: parse_args` | `--provenance` defaults to `demo`, so live data is labelled "demo" unless the flag is given | read from source | default to the run mode |
| B-09 | `gui_api.py` constants | link-outage (3 s) and stale (5 s) thresholds are hardcoded, not read from the monitor config | read from source | read from config |
| B-10 | `tail.py: poll` | A truncated or replaced file is re-read from the start without raising `new_file`, so records can be processed twice | read from source, not reproduced | flag it as a new run |
| I-02 | vendored `impact.py: assess_mission_impact` | An alert position of exactly (0, 0) is treated as real: distance 14,949,558 m and still "near WP5 (SOUTHWEST)" | reproduced | treat (0,0) as no position (the adapter does this only for the last-known fallback) |
| G-06 | `topbar.js:36-38` | The "LIVE TELEMETRY" badge means "the backend answered", not "telemetry is fresh". It was green while the link showed CRITICAL_OUTAGE | seen in screenshots | tie the label to data age |
| G-07 | `summary_cards.js:66` | the flight mode string is inserted into the page without escaping (it became a free string after the earlier mode change) | scan of all templates found this and one local constant | escape it |
| M-01 | `src/course_monitor/render_map.py` | begins with a UTF-8 byte-order mark (harmless, Python imports it) | read | strip it |
| T-02 | `run_tests.py` | a missing Node prints a note and the run still passes | read from source | fail or warn loudly |

## 6. Design limitations and risks (not bugs)

- R7 cannot fire on live monitor data (no roll or pitch); R4 uses `alt_msl` as a barometer proxy; the live feed has no barometer.
- An incident groups all events of one rule for the whole run, so a rule that was once CRITICAL keeps the incident CRITICAL (and non-acknowledgeable) even if a later episode is only a warning. This matches the dashboard's own rule, but it can surprise an operator.
- M3 and R3 overlap (two incidents for one GPS problem).
- The risk score is experimental: S is always 0 and the link term is partial (B-07).
- The API has no login. Defaults are loopback only.
- Detector and impact are pinned to one commit each; newer commits are not picked up.
- State is in memory. A backend restart re-reads the feed from the start; acknowledgements are restored from the audit file.
- Whole-file re-render of the dashboard when data changes (pan and zoom reset).

## 7. Experiments run (saved in `docs/audit_repro/`)

Run from the project root, for example `python docs\audit_repro\audit1_detector_inputs.py .`

| Script | Checks | Result |
|---|---|---|
| `audit1_detector_inputs.py` | detector with null, unknown, zero and NaN inputs | D-01, D-02, D-03, D-05 confirmed |
| `audit2_backend_api.py` | batch with a malformed first event (**refuted**: no loss), NaN timestamp (B-02), foreign-origin POSTs (B-05; acknowledge not exposed), event cap (B-04), risk link term (B-07), path traversal on `/ui` (**refuted**: blocked) | as listed |
| `audit3_batch_loss.py docs\audit_repro\audit2_backend_api.py` | malformed repeat event | B-03 confirmed |
| `audit4_stale_gps.py` | raw GPS stops updating | D-04 confirmed |

Hypotheses that I tested and could **not** reproduce, so they are not listed as bugs: path traversal through `/ui`; acknowledge or decision from another site; loss of alerts for a malformed first event.

## 8. Tests

Commands and results from this session (clean state, compiled caches deleted first):

```
python run_tests.py
  PASS  Detector - original tests (vendor)        16 passed
  PASS  Mission impact - original tests (vendor)  15 passed
  PASS  Backend, adapter, real detector + impact  75 passed
  PASS  Course monitor                            145 passed
  PASS  Dashboard (Node)                          22 passed (14 dashboard logic, 8 live refresh)
  PASS  Vendored code unchanged (SHA-256)         ok        -> ALL SUITES PASSED, exit code 0
```

Backend tests per file: API 8, pipeline 7, real-module 5, tail/store/config 19, GUI adapter 9, evidence 1, review 11, detector integration 15 = 75.
Monitor tests per file: config 18, course-from-tlog 3, feed/alerts 27, geo 9, modes 18, monitor 23, render 16, replay 7, telemetry 10, waypoints/config 14 = 145.

Also run: `pip check` (no broken requirements); syntax parse of all own Python (clean apart from the BOM in `render_map.py`, M-01); browser click test of Acknowledge and Approve (passed).

Test-quality notes:
- The backend and monitor suites cannot run in one pytest process (two `conftest.py` modules with the same name), hence `run_tests.py`.
- Most replay tests use synthetic recordings; the detector evidence rests on **one real flight and three injected attacks** from Yassin's data.
- No automated browser test exists; the dashboard suites test state logic only. The click test above was a one-off manual script.
- There is no test for `main.py`, `demo.py` or `run_tests.py` themselves, and no concurrency test against a running server.
- Requirements are unpinned (`>=`), no lock file. Installed during the audit: fastapi 0.165.0, uvicorn 0.54.0, pymavlink 2.4.50, PyYAML 6.0.3, folium 0.20.0.

## 9. Unverified claims

- Anything involving ArduPilot SITL, the VMware machines (they were unreachable from Windows earlier), or a real aircraft.
- That ArduPilot sends (0, 0) raw GPS when it has no fix (D-03).
- That the live monitor feed behaves like replay (timing, message rates, clock).
- Performance under sustained load and long flights (only B-04's snapshot size was measured).
- Detector accuracy beyond Yassin's four recordings: false-alarm rate on other flights is unknown.
- Whether Tamer has an unpushed combined tree; the identity links `willix-7` = Yassin and `Bluemoth673` = Tamer.
- Every dashboard page I did not open as a browser page (Defense, Analytics, UAVs, Settings were read from source, not screenshotted).

## 10. Corrections made to existing documents (this session)

| File | Change | Why |
|---|---|---|
| `docs/ENGINEERING_COMPLETION_REPORT.md` | monitor start command fixed (run from the project root with `PYTHONPATH=src`) | the written command fails (reproduced) |
| `README.md` | added two limitations: dashboard placeholder content, and a failed detector load not being shown on the dashboard | both were true and unstated |
| `integration-notes/INTEGRATION_GAPS.md`, `SYSTEM_MAP.md` | added a historical-note banner | they still said the detector, impact and GUI were missing |

## 11. Recommended fixes, prioritised

| Priority | Fix | Files to change |
|---|---|---|
| 1 | Make detector and impact status visible: truthful banner, status in the snapshot, a dashboard warning (B-01, D-01) | `main.py`, `gui_api.py`, `gui/.../topbar.js` |
| 2 | Make the placeholder pages honest: hide or label Defense, sparklines, Analytics default, UAVs fixed text, photo panel (G-01 to G-05) | `gui/.../views_manager.js`, `summary_cards.js`, `topbar.js`, `incident_details.js` |
| 3 | Harden ingest: per-event error handling, timestamp validation (B-02, B-03) | `pipeline.py`, `store.py`, `gui_api.py` |
| 4 | Protect `POST /api/reset` and add operator identity and a tamper-evident audit log (B-05, B-06) | `app.py`, `gui_api.py`, `dashboard_state.js` |
| 5 | Agree with Yassin and Tamer: attribution for stale or no-fix GPS, null handling, M3/R3 policy (D-01 to D-04); verify on SITL | `feed.py` (monitor), vendored detector via its owner |
| 6 | Incident history without the 2,000-event cap; send only recent events (B-04) | `store.py`, `gui_api.py` |
| 7 | Impact hints for R2, R4, R7; wording of the link-loss sentence; (0,0) positions (I-01, I-02) | `adapters.py`, vendored impact via its owner |
| 8 | Housekeeping: strip the BOM, remove the empty `tests/monitor/`, runner warning for missing Node, pin dependencies (M-01, T-02) | `render_map.py`, `run_tests.py`, `requirements.txt` |
