# Detection engine investigation

Date: 2026-11-27. Scope: is Yassin's anomaly-detection engine present, did Tamer integrate it, and does UAV-ARES run it?
Method: read-only. GitHub REST API (branches, file trees, commits, pull requests, events) and two branch archives
downloaded into a scratch folder. No `git` command was run, nothing was fetched, pulled, switched or written, and the
project, the original packages and the network configuration were not changed. Tests were run on the scratch copies,
and on the unified project with the modules supplied only through environment variables or command-line options.

## 1. Executive conclusion

**Partially.** The truth has three layers:

| Question | Answer | Basis |
|---|---|---|
| Does Yassin's detector exist? | **Yes.** `ares_anomaly_detector/` on branch `willix_7`, head `90e4f43` (2026-11-25), 296 files. | Verified (GitHub tree, downloaded, tests run) |
| Did Tamer push the detector *source* inside his integrated code? | **No.** No pushed branch other than `willix_7` contains it. | Verified (every branch tree and Python content checked) |
| Did Tamer integrate it at the *interface* level and push that? | **Yes.** Commit `ebe1c77` (2026-11-26) adds `DetectorAdapter`, the pipeline glue and tests that load the detector from a configurable folder. | Verified |
| Does the unified UAV-ARES project contain the detector? | **No.** It contains only the adapter. | Verified |
| Does it run the detector? | **Only if the detector is supplied.** Default run: not loaded. With the real module supplied it runs and works. | Verified by execution |

The earlier statement "the detector is missing" was correct for this workspace but incomplete: the code exists on GitHub
and was never merged with Tamer's branch. Tamer's words ("took Yassin's part, integrated it and pushed") are true for the
integration code and untrue if they mean the detector code is inside the pushed backend branch.

## 2. Evidence

### 2.1 Local sources (nothing found)
- Content search of the unified project and all three original packages for `AnomalyDetector`, `process_frame`,
  `R1_KINEMATIC`, `detection.py`, `ares_anomaly_detector`, `assess_mission_impact`: hits only in Tamer's glue
  (`adapters.py`, `pipeline.py`, `config.py`, `demo.py`, `dashboard.py`, `__main__.py`), its tests, the monitor's `feed.py`/`alerts.py`
  (field-name comments) and documentation. **No implementation file.** No file named `*detect*`, `*anomal*` or `*impact*`.
- No `.git` folder exists in any local package. The archives were searched without extraction by name and content:
  `UAV-Defense-Ubuntu-main (2).zip` (307 files), its nested `UAV-Defense-Ubuntu-main (1).zip` (19 files) and both
  `simulation/test1Gather/tools/Explination.zip` (2 files each). **None contains the detector or mission-impact code.**
- Earlier I did not look beyond the workspace. That is why the first conclusion stopped at "missing".

### 2.2 GitHub (repository `saifgebril/UAV-Defense-System`, formerly `UAV-Defense-Ubuntu`)
- The old and new names are the same repository (id `1432536762`; GitHub redirects). Last push: 2026-11-26 19:17 UTC.
- 10 branches: `Belal-Ashraf`, `Moth673`, `Saif_Gebril`, `Seif_Emad`, `ahmedelgazairy306-star-patch-1`,
  `feature/demo-pipeline-glue-and-api`, `feature/demo-telemetry-replay-feed-alerts`, `feature/uav-core-checkpoint`, `main`, `willix_7`.
- File trees of all 10 branches searched for `detect|anomal|impact|rules|thresholds`: hits **only** on `willix_7`
  (31 paths, the detector) and `Belal-Ashraf` (5 paths, mission impact).
- `feature/demo-pipeline-glue-and-api` (Tamer's backend branch, file count 79): no detector or impact file.
- `main` (19 files): skeleton only.

### 2.3 Commit evidence

Tamer's integration, author handle `Bluemoth673`, 2026-11-26:

| Commit | Message | What it added |
|---|---|---|
| `ebe1c77` | feat(backend): pipeline glue - feed to detector to mission impact to state | `configs/backend.yaml`, `src/ares_backend/{adapters,config,pipeline,store,tail,__init__}.py`, `requirements.txt`, 4 test files incl. `test_real_modules.py`. **12 files, none is a detector.** |
| `a35372c` | feat(backend): FastAPI API, WebSocket stream and fallback dashboard | `__main__.py`, `app.py`, `dashboard.py`, `test_api.py` |
| `612ff1f` | feat(backend): one-command replay demo and documentation | `demo.py`, READMEs |

`adapters.py` states the design: "Both are imported from a configurable folder, so each person's code stays in their own branch
until the branches are merged." So the detector was deliberately **not** copied. The SRS (section 4) says the results were
reproduced from clean copies of `willix_7` `90e4f43`, `Belal-Ashraf` `ec83508` and the backend `612ff1f`. That is consistent with
Tamer running the three branches side by side, and nothing shows that combination was pushed as one tree.

Yassin's detector: author handle `willix-7`, branch created 2026-11-11, last commit `90e4f43` 2026-11-25
("add R4, R7, and R3 sentinel unit tests and clean README"). The 8 most recent commits were read; all are by `willix-7` (R4, R7, R3 guards, evaluation sweeps, alert regeneration, cleanup).

Mission impact: author handle `Beloman-bolobol999`, commit `ec83508` 2026-11-25 ("Folder containing the impact on the
ground station"). **Pull request #1 (`Belal-Ashraf` into `main`) is open and not merged.**

Other pushes: `343864b` on `main` (2026-11-26 19:17 UTC) only edits `README.md` (the repository rename), so the 19:06 UTC local
copies missed no code. `87a4c95` on `ahmedelgazairy306-star-patch-1` only uploads the dashboard zip.

### 2.4 Provenance
- `willix-7` is Yassin's account: **inferred**. The SRS (Appendix A and B) assigns the detector to Yassin Walid and to branch `willix_7`;
  the branch content (`ares_anomaly_detector`, README "ARES Disruptor") matches. The account-to-person link itself is not stated in the evidence.
- `Bluemoth673` is Tamer: **inferred**. The account authored every backend and glue commit the SRS assigns to Tamer, and the
  replay commits the SRS describes as "implemented on the branch, pushed, awaiting [Seif Osama's] review".
- Belal's module contains `adapt_yassin_alert(a)`: Belal wrote it to consume Yassin's alert format.

## 3. What the detector is and does

Telemetry-based, rule-based anomaly detector for ArduPlane (read-only: it never sends a command). Location (downloaded copy):
`ares_anomaly_detector/` = `src/` (13 files, `detection.py` 507 lines), `thresholds/plane.yaml`, `tests/test_detector.py`,
`docs/detection_rules_spec.txt`, `data/processed/` (real flight and three attack scenarios).

### 3.1 Rules (thresholds from `thresholds/plane.yaml`, summarised in its README)
| Rule | Checks | Warn / Crit |
|---|---|---|
| R1_KINEMATIC | Speed implied by consecutive raw GPS positions | > 48 / >= 55 m/s |
| R2_SPEED_DELTA | abs(airspeed - groundspeed) | > 8 / > 14 m/s |
| R3_GPS_HEALTH | fix < 3, satellites < 6 or EPH > 3.0 (sentinel-guarded) | any / worse |
| R4_VERTICAL | climb rate; GPS vs barometric altitude | > 12 m/s / > 25 m |
| R5_GPS_EKF_DIV | raw GPS vs fused position | > 25 / > 35 m |
| R6_DRIFT | windowed displacement speed vs groundspeed | > 4.5 / > 7 m/s |
| R7_ATTITUDE | roll / pitch | 65 / 45 deg, 75 / 60 deg |

Guards: 10 s cold-start suppression; sensor rules need armed; aerodynamic rules need armed and altitude >= 5 m.
Persistence and clearance counters per rule open and close alerts.

### 3.2 How it works (high level)
`AnomalyDetector(vehicle_type).process_frame(row)` is called once per telemetry record.
1. `SchemaAdapter` maps the row to canonical fields using alias lists. The aliases include exactly the monitor feed's names
   (`relative_time_sec`, `raw_lat`, `raw_lon`, `lat`, `lon`, `alt_relative`, `groundspeed_fused`, `gps_fix_type`,
   `satellites_visible`, `eph`, `raw_alt`, `alt_msl`). A missing mandatory field fails loudly.
2. Guards, then each rule compares against thresholds loaded from `thresholds/<vehicle>.yaml` (path relative to the file).
3. `AlertManager` runs the lifecycle TRIGGERED, then ACTIVE (repeat every 3 s), then RESOLVED, and returns `Alert` objects.

### 3.3 Inputs, outputs, dependencies
- Input: a dict per record (feed record). `roll_deg` and `pitch_deg` are needed for R7 and are **not in the live monitor feed** (SRS FR-02).
  R4's "barometric" altitude is the EKF `alt_msl` (documented proxy).
- Output: `Alert.to_dict()`: `alert_id, timestamp, flight_time_s, state, rule_id, rule_name, severity, confidence, description,
  telemetry_context, metrics, mitigation_hint`. The backend adds `source: ares_detector`.
- Dependencies: PyYAML. Its tooling also uses pymavlink, matplotlib, pytest. `detection.py` imports `alert_generator` by plain name,
  so its `src/` folder must be on `sys.path` (the adapter does this).
- Timestamp detail: `detection.py` never passes a timestamp to alerts, so `timestamp` is the wall clock (`time.time()`).
  `flight_time_s` is on the data's own clock.

## 4. Does UAV-ARES invoke it?

Yes, by design, but only through `src/ares_backend/adapters.py` (`importlib.import_module("detection")` from the configured
folder). Nothing else imports it.

- **Default run (`python main.py`)**: `detector.loaded = False`, error
  `FileNotFoundError: detection.py not found in ...\UAV-ARES\vendor\ares_anomaly_detector\src`. Same for mission impact.
  The backend keeps running and reports this in `/api/status`.
- **With the modules supplied** (`--detector-src`, `--impact-src`, or `ARES_DETECTOR_SRC` / `MISSION_IMPACT_SRC` for tests): loaded, no frame errors.

## 5. What actually runs, step by step

1. Input: a `.tlog` replay (`ReplaySource`) or live UDP (`MavlinkSource`) in `src/course_monitor/sources.py`.
2. Parse and normalise: `feed.py` builds the telemetry record; unknown values become null.
3. **Course-monitor rules M1 to M4** (`monitor.py`, `alerts.py`): course deviation, stale GPS, invalid fix, link loss. **Always run.**
4. Feed files: `telemetry_feed_*.jsonl` and `alerts_*.jsonl`.
5. Backend `Pipeline` tails both files. Each telemetry record goes to `DetectorAdapter.process` (**R1 to R7, only if loaded**).
   Monitor alerts and detector alerts then pass through `ImpactAdapter.enrich` (**only if loaded**) into the `StateStore`.
6. `gui_api.py` turns episodes into dashboard incidents; `/api/v1/snapshot` serves them; the dashboard polls it once a second.
7. Operator acknowledgement and decisions are recorded in `results/ops/operator_actions.jsonl` (no command to the aircraft).

The course monitor's M1 to M4 and Yassin's R1 to R7 are **separate components** with different rule IDs; they are not the same engine.
Without the detector, GPS jumps, drift, speed or altitude anomalies and attitude faults are **not detected** (the monitor never sees a
raw-vs-fused GPS disagreement). Earlier replays with a GPS jump produced zero alerts for exactly this reason.

## 6. Verification by execution

All on 2026-11-27. Genuine modules supplied from the scratch copies of `willix_7` `90e4f43` and `Belal-Ashraf` `ec83508`.

| Check | Result |
|---|---|
| Detector's own suite (`ares_anomaly_detector/tests`) | 16 passed (matches the SRS) |
| Mission-impact suite | 15 passed (matches the SRS) |
| Unified backend suite, modules **not** supplied | 55 passed, 5 skipped |
| Unified backend suite, modules supplied (env vars) | **60 passed, 0 skipped** (the 5 real-module tests run) |
| Yassin's real normal flight (1,267 records) through the unified pipeline | detector events 0, **no incidents** |
| SC-01 step jump | **R1, R5, R6** CRITICAL |
| SC-01b slow drift | **R6** WARNING |
| SC-02 GPS degradation | **R3** CRITICAL |
| Synthetic replay with a simulated GPS jump | R1, R5, R6 with impact text such as "position may be spoofed, route to next waypoint unreliable" |

The four fixture rows reproduce the README and SRS results exactly through the unified project's real pipeline
(feed file, `DetectorAdapter`, `ImpactAdapter`, store, dashboard API), with no project code changes.

## 7. Problems, gaps and wrong assumptions

1. **Not merged anywhere.** The detector (`willix_7`), mission impact (`Belal-Ashraf`, open PR #1) and the backend are on three
   separate branches. The tree of `willix_7` also carries unrelated files (vendored ArduPilot test headers, `ArduPlane/logs`,
   a 9 MB raw log, `data/raw/*.parm`). That is the SRS risk RK-08, so copy only the detector folder, never merge the branch.
2. **Timeline mismatch in my GUI adapter (new, found now).** Detector alerts use wall-clock `timestamp`; the monitor's use the
   recording's clock. In **replay**, my "risk duration" and "year of the incident id" mix the two (a detector incident showed
   `INC-2026-*` while monitor incidents show 2027). The risk duration can be inflated for detector incidents in replay. Live runs are
   not affected. Fix: use `flight_time_s`, which both producers provide on the data's clock.
3. **R4 false alarms on my synthetic recordings** are a fixture artefact (`raw_alt = 50`, `alt_msl = 100`). They are not a detector fault:
   the detector's own test on real data shows zero false alarms. Use Yassin's real fixtures for clean-flight checks.
4. **R7 cannot fire from the live monitor feed** (no roll or pitch). R4 depends on the altitude proxy. Both are known SRS partials.
5. **Impact typing:** `RULE_TYPE_HINT` covers R1, R3, R5, R6 and M1 to M4. R2, R4 and R7 fall back to the generic sentence
   ("Alert may affect the mission near ...").
6. **Two overlapping sources:** M3 (invalid fix) and R3 (GPS health) can both fire for one cause, giving two incidents.
7. **Wrong assumption corrected:** "detector and impact are missing" meant "absent from the workspace", not "never pushed".

## 8. Mission-impact findings (separate component)

- Exists: branch `Belal-Ashraf`, commit `ec83508` (2026-11-25), author handle `Beloman-bolobol999`. **Pushed to the branch but not merged**
  (open PR #1 to `main`).
- Code: `mission_impact_code/src/shared/mission_impact/{__init__,geo,impact,waypoints}.py` (204 lines) and
  `mission_impact_code/tests/mission_impact/test_mission_impact.py` (15 tests, all pass).
- API used by the backend: `assess_mission_impact(alert, waypoints, last_known)` and `load_mission_waypoints(path)`.
  `classify(alert)` picks the impact type by keywords in `rule` + `message` (SRS FR-36, partly done), which is why the adapter's `RULE_TYPE_HINT` exists.
  `adapt_yassin_alert` adapts Yassin's alert shape.
- The unified project invokes it through `ImpactAdapter` (default: not loaded; with the module: loaded, 2 waypoints, sentences produced).
- It is independent of the detector: it also enriches the monitor's M1 to M4 alerts.

## 9. Recommended next steps (prioritised)

1. **Vendor the two modules unchanged** into `UAV-ARES/vendor/` from the exact commits: `ares_anomaly_detector/` (`src/`, `thresholds/`,
   `tests/`, `docs/`, `data/processed/`, README; skip `data/raw/` and the png) from `willix_7` `90e4f43`, and `mission_impact_code/src/shared/mission_impact/`
   plus its tests from `Belal-Ashraf` `ec83508`. Add a `VENDOR.md` with commit hashes and dates. No code edits. Expected result: backend suite 60 passed, 0 skipped,
   and the dashboard shows R-rule incidents. (Not done yet: it needs your go-ahead.)
2. **Fix the timeline mismatch** in `gui_api.py` (use `flight_time_s`) and add a test with a detector-style alert.
3. **Add Yassin's four real flights as integration fixtures** (converted feed files, attributed) so clean-flight and attack checks use real data.
4. **Ask Tamer** which commit holds his combined tree, if any, and whether there is unpushed work on his machine or the defensive VM (not inspectable from here).
   Ask Belal to get PR #1 merged or confirm the commit to use, and ask Yassin to confirm `willix_7` `90e4f43` is final.
5. **Live feed gaps for R4 and R7:** add roll, pitch and a barometric altitude to the monitor feed (Seif Osama's area).
6. **Impact typing:** extend `RULE_TYPE_HINT` for R2, R4 and R7, or have Belal's `classify` use `rule_id` (FR-36).

## 10. Limits of this investigation
- Not inspectable: Tamer's local machine, unpushed commits, VM disks (including the defensive VM), and private forks.
- GitHub's events log returned only 19 events (none from 26 November), so push history comes from commits and the branch list, not the events log.
- Handle-to-person links (`willix-7` = Yassin, `Bluemoth673` = Tamer) are inferences from the SRS and commit content.

## 11. Reproduce

```
# modules from the scratch copies (paths shortened)
set ARES_DETECTOR_SRC=<willix_7>\ares_anomaly_detector\src
set MISSION_IMPACT_SRC=<Belal-Ashraf>\mission_impact_code\src\shared
set PYTHONPATH=src
python -m pytest tests\ares_backend -q            # 60 passed, 0 skipped
python main.py --feed-dir <feed> --detector-src %ARES_DETECTOR_SRC% --impact-src %MISSION_IMPACT_SRC%
```

---

## 12. Integration outcome (added 2026-11-27, after the investigation above)

Sections 1 to 11 are the original findings and are unchanged. What was done about them:

| Recommendation in section 9 | Outcome |
|---|---|
| 1. Vendor the two modules unchanged | **Done.** `vendor/ares_anomaly_detector` (`willix_7` @ `90e4f43`) and `vendor/mission_impact` (`Belal-Ashraf` @ `ec83508`), 31 files, original folder layout kept, `vendor/VENDOR.md` and `SHA256SUMS.txt` record provenance and prove no edits. Excluded: raw logs, plots, ArduPilot files, caches. |
| 2. Fix the timeline mismatch | **Done** in `DetectorAdapter.process` (alert re-stamped with the record's timestamp, detector's own value kept as `detector_wall_timestamp`). Two tests fail if the fix is removed. Also checked: the detector's ACTIVE cadence follows `flight_time_s`, so it was never wall-clock driven. |
| 3. Add Yassin's real flights as integration fixtures | **Done** without copying large files: `tests/ares_backend/test_detector_integration.py` converts the vendored CSVs at test time. |
| 4. Ask Tamer / Belal / Yassin | **Open**: needs people. Belal's PR #1 is still open; Tamer's possible unpushed combined tree is unknown. |
| 5. Live feed gaps for R4 and R7 | **Not solved, documented.** The monitor feed has no roll/pitch. `/api/status` now reports `detector.input_gaps` instead of letting R7 fail silently. |
| 6. Impact typing for R2, R4, R7 | **Open** (generic sentence). |

Verification after integration (all run): detector 16/16, mission impact 15/15, backend 75 passed and 0 skipped, course monitor 145, dashboard 22, vendored files unchanged.
Yassin's four real flights through the unified pipeline with the default configuration: normal 0 incidents; SC-01 R1+R5+R6; SC-01b R6; SC-02 R3, each with impact text, evidence and
resolved-incident risk A = 0.1. Link loss and recovery through the real monitor: M4 and M2 raised at 43.25 s and 45.25 s and resolved at 50.0 s.
Full detail: `docs/ENGINEERING_COMPLETION_REPORT.md`.

The conclusion in section 1 still stands as history: Tamer's pushed work contained the loading code, not the detector. The unified project now contains the detector as vendored code,
and runs it by default.
