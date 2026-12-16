# UAV-ARES line-by-line review: status (2026-12-16, branch 09-SaifGebril)

## Reviewed
| Module | Lines | Result |
|---|---|---|
| src/ares_agent (onboard agent) | ~700 | 8 bugs fixed (GPT-02/03/05/06/07/08/20, GEM-12); GPT-01 ground beacon being added (team decision: option a) |
| src/ares_ml | ~500 | 5 bugs fixed (GPT-21/22/23/24/25) |
| src/ares_backend: pipeline, store, tail, app, gui_api, adapters | ~1,600 | 11 bugs fixed (GPT-10/11/12/13/16/26/27/28/29/30/32) + NEW-01 |
| src/course_monitor: monitor.py, geo.py, alerts.py, feed.py (the live path) | ~1,230 | clean |

All fixes have regression tests in tests/*/test_*_09.py; run_tests.py = ALL SUITES PASSED.

## Line-by-line review of the rest: DONE (except the GUI, parked)
Read line by line: agent link.py, config.py, __main__.py; backend gui_api.py (all), __main__.py, main.py; course_monitor sources.py, telemetry.py, storage.py, cli.py, render_map.py (escaping checked: html.escape + textContent, no injection). Scanned for risk patterns only (safe_load, eval, bind address, CORS): course_monitor/config.py, models.py, backend config.py, demo.py, dashboard.py.
Fixed (with tests in tests/ares_backend/test_review_09.py; ALL SUITES PASSED):
- NEW-02 fixed: gui_api ref = newest episode (store.alerts() is newest first).
- NEW-04 fixed: removed dead agent option policy.act_on_attack_with_link (no code read it).
- NEW-05 fixed: system_status now warns on detector call failures (counted since fix GPT-10) and on a failing ground beacon.
- NEW-06 fixed: storage.py duplicate flushes removed.
- NEW-07 fixed: backend code defaults were host 0.0.0.0 + CORS "*"; now 127.0.0.1 + no CORS (matches the shipped YAML). 2 old tests that asserted the unsafe defaults were updated (test_api CORS test now checks "configured origin allowed, none by default").
- NEW-03: not ours. Belal's classifier has only 6 types (impact.py:5-12); mapping R2/ML into one of them would give a wrong sentence. -> vendor list V-5.

## Vendor list (report to owners, do not edit vendor/)
- V-1 Yassin: R2 compares airspeed vs groundspeed = wind; 12 m/s wind trips it (test 3: 4x R2, 2 CRITICAL). High.
- V-2 Yassin: cold start from first frame, not takeoff -> R6 FP in the climb (tests 1, 3). Medium.
- V-3 Yassin: R1/R5/R6 fired in turbulent wind (test 3). Cause not pinned down (threshold vs SITL turbulence). Needs investigation.
- V-4 Yassin: a plain GPS dropout looks like spoofing (audit D-04, documented, not reproduced here).
- V-5 Belal: classifier lacks types for R2/R4/R7/ML -> generic impact sentence. Low.
- Ours, related: the feed has no roll/pitch/baro -> R7 can never fire, R4 uses a proxy (course_monitor feed could add ATTITUDE / SCALED_PRESSURE fields). ML feature |airspeed - groundspeed| has the V-1 wind problem (Tamer).

## Open findings (historical list, see the fixes above)
- NEW-02 (to confirm with a test first): gui_api.py `ref = active[-1] if active else episodes[-1]`. store.alerts() returns episodes newest first, so `[-1]` picks the OLDEST episode. The incident text/location may then come from the first episode instead of the latest.
- NEW-03 (low): adapters.py RULE_TYPE_HINT has no entry for R2_SPEED_DELTA, R4_VERTICAL, R7_ATTITUDE, ML_ANOMALY. Those alerts get the generic impact sentence.
- From the baseline tests (not code bugs, owners must decide):
  - Wind false positives: R2 (airspeed vs groundspeed) is wind by definition -> Yassin (vendor). ML feature |airspeed - groundspeed| has the same problem -> Tamer.
  - R6 false positive in the takeoff climb (vendor cold start counts from the first frame) -> Yassin.
  - ML trained on 1 flight (854 frames) -> Tamer (more normal flights with wind and turns).
  - M1 fires at every corner: demo_course.waypoints is too tight for a plane (~80 m turns). Use a bigger SITL mission or adjust corner_allowance_m.

## Rejected external claims (checked against the code)
~~GEM-13 (cap counts attempts: by design),~~ *Corrected 16 Dec:* GEM-13 was CONFIRMED by the live test 4: three failed sends used up all 3 actions. Fixed (a failed send doesn't count, the cooldown stays). Also found live: NEW-08, link.py took MAVProxy's GCS heartbeat as the target, so every live mode change failed. Fixed in link.py, tests/ares_agent/test_link_09.py.
Still rejected: GEM-16 (no backward-state path; add_event holds one lock), GEM-17 (zero-length segment guarded, geo.py:94), GPT-31 (monitor filters system_id before the feed, monitor.py:132-145).

## PARKED (Saif's decision 2026-12-16): only the GUI
| Module | Lines | Note |
|---|---|---|
| gui/ (Ahmad's dashboard, plain JS) | ~5,900 | parked; bug fixes only, no refactor (decision) |

## In progress (being reviewed now)
| Module | Lines | Note |
|---|---|---|
| src/course_monitor: config.py, sources.py, storage.py, telemetry.py, render_map.py, cli.py | ~1,900 | |
| src/ares_backend: config.py, demo.py, dashboard.py, __main__.py, rest of gui_api.py (risk, ops log) | ~600 | |
| src/ares_agent: config.py, link.py, __main__.py | ~260 | link.py = the only send path, review before any live (non-dry-run) demo |
| main.py, run_tests.py, tools/, configs/*.yaml, examples/*.yaml | | |
| Docs vs SRS (latest SRS PDF: Grad_Project/UAV-ARES_SRS_Clean.pdf, to confirm) | | requirement-by-requirement check not done |
| vendor/ (Yassin, Belal) | | review only, findings go to the owners |

## Still open decisions
- Agent default `dry_run: false` -> make `true` the default + an explicit live switch? (asked, no answer yet)
- GPT-09 monotonic clock in agent timers (low risk in SITL), GPT-34 SITL boundary, GPT-14/15/17/18/19/33/36: see TRIAGE_2026-12-16.md.
