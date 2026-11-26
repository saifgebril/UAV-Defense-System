# Engineering completion report

Date: 2026-11-27. Project: `UAV_Project\UAV-ARES`. Status: telemetry replay, detection, mission impact, backend and dashboard are integrated
and verified on replay. Not yet connected to the ArduPilot simulator, not validated for real flight.

## 1. What was built

| Part | Where | Origin | State |
|---|---|---|---|
| Telemetry monitor | `src/course_monitor/` | team (telemetry branches) | integrated, 145 tests |
| Anomaly detector (R1-R7) | `vendor/ares_anomaly_detector/` | Yassin, `willix_7` @ `90e4f43` | **vendored unchanged**, 16 original tests |
| Mission impact | `vendor/mission_impact/` | Belal, `Belal-Ashraf` @ `ec83508` | **vendored unchanged**, 15 original tests |
| Backend glue and API | `src/ares_backend/` | Tamer, `feature/demo-pipeline-glue-and-api` (branch head `612ff1f`; the local copy has no git data, so matching it is assumed) | integrated, plus fixes below |
| Dashboard adapter and operator log | `src/ares_backend/gui_api.py` | new | integrated |
| Operator dashboard | `gui/` | team dashboard (zip) | integrated, small changes below |
| Single entry points | `main.py`, `run_tests.py` | new | done |

No detector or mission-impact logic exists outside `vendor/`. `vendor/SHA256SUMS.txt` proves the 31 vendored files are unmodified (checked on every `run_tests.py`).

## 2. Architecture

```
.tlog replay or live UDP
  -> MavlinkSource / ReplaySource  (src/course_monitor/sources.py)
  -> monitor.py + feed.py          normalised record; rules M1-M4 (alerts.py)
  -> results/.../logs: telemetry_feed_*.jsonl, alerts_*.jsonl
  -> Pipeline (src/ares_backend/pipeline.py): tails both files
        record  -> DetectorAdapter -> vendor detection.AnomalyDetector.process_frame  -> R1-R7 alerts
        alerts (monitor + detector) -> _handle_alert -> ImpactAdapter -> vendor mission_impact.assess_mission_impact
  -> StateStore (in memory): telemetry, track, alert events, episodes
  -> GuiAdapter (gui_api.py): incidents, vehicle state, map data; OperatorLog (audit file)
  -> /api/v1/snapshot  (+ POST acknowledge / decision)
  -> gui/ (polls once a second)
```

### 2.1 Detection pipeline (R1-R7)
1. `Pipeline._handle_record` stores the record, then calls `DetectorAdapter.process(record)`.
2. The adapter calls the vendored `AnomalyDetector.process_frame(dict(record))`. The detector's `SchemaAdapter` already accepts the
   monitor's field names (`relative_time_sec, raw_lat, raw_lon, lat, lon, alt_relative, groundspeed_fused, gps_fix_type, satellites_visible, ...`).
3. Each returned `Alert` becomes a dict (`to_dict()`), tagged `source: ares_detector`, and **re-stamped with the record's timestamp** (the detector's
   own wall-clock value is kept as `detector_wall_timestamp`).
4. The alert flows through the same `_handle_alert` path as the monitor's M1-M4 alerts. Impact is worked out once per alert id and reused.
5. A load failure never stops the backend: `/api/status` reports `detector.loaded`, `error`, `frame_errors`, `events_emitted`, `input_gaps`.

### 2.2 Mission-impact pipeline
1. `ImpactAdapter` loads `mission_impact` and the mission file (`.waypoints` or course YAML) once.
2. For each new alert it builds a view (`rule` = rule name + a keyword hint from `RULE_TYPE_HINT`, `message`, lat/lon from the alert's context) and calls
   `assess_mission_impact(view, waypoints, last_known)`. It keeps `affected_waypoint`, `affected_waypoint_reason`, `impact`.
3. `gui_api.py` puts the sentence in the incident's `plain_explanation` and `recommendation.what_to_do`, and the nearest waypoint name in `location.area_label`.
4. The map's planned route comes from the mission module when loaded, otherwise from the mission file directly.

### 2.3 Operator pipeline
`POST /api/v1/incidents/{id}/acknowledge` and `.../recommendation/decision` append to `results/ops/operator_actions.jsonl` and never send anything to the aircraft.
Critical and resolved incidents refuse both. State is restored from the file on restart (same incident id, acknowledgement, decision).

## 3. Defects found and fixed during integration

| Defect | Fix | Regression test |
|---|---|---|
| Detector alerts carry wall-clock time, monitor alerts the recording's time; replay mixed them (risk duration, incident year) | Re-stamp in `DetectorAdapter.process` | `test_detector_alerts_use_the_telemetry_clock_not_the_wall_clock`, `test_restamp_keeps_the_detectors_own_time` (both fail if the fix is removed: mutation-checked) |
| Detector silently treats missing roll/pitch as 0, so R7 can never fire on the live feed and nothing says so | `DetectorAdapter.input_gaps()` in `/api/status` | `test_input_gaps_are_reported_not_hidden`, `test_live_monitor_feed_has_no_roll_pitch_...` |
| Real-module tests skipped (old paths) | defaults point at `vendor/` | 5 tests now run |
| Backend config pointed at folders that did not exist | `configs/backend.yaml`, `demo.py` defaults aligned to `vendor/` | `test_shipped_backend_config_loads` |
| Earlier phase (Sonnet review): clock mix in "new activity", race in incident ids, fragile audit file, spoofable ack time, resolved CRITICAL keeping high risk, open CORS/bind defaults, dashboard wiped on outage, hardcoded labels | fixed in `gui_api.py`, `app.js`, `dashboard_state.js`, `backend.yaml` | `tests/ares_backend/test_gui_review.py`, `tests/live_snapshot.test.js` |

Checked and found **not** a problem: the detector's ACTIVE repeat cadence follows `flight_time_s` (data clock), not the wall clock, so a fast replay and a live flight behave alike.

## 4. Test evidence (2026-11-27, all actually run)

`python run_tests.py`:

| Suite | Result |
|---|---|
| Detector, original tests, vendored copy | 16 passed |
| Mission impact, original tests, vendored copy | 15 passed |
| Backend incl. real detector and impact (`tests/ares_backend`) | 75 passed, 0 skipped (was 34 passed, 5 skipped before vendoring) |
| Course monitor | 145 passed |
| Dashboard logic and live refresh (Node) | 22 passed |
| Vendored files unchanged (SHA-256) | ok |

New integration tests (`tests/ares_backend/test_detector_integration.py`, 15) use Yassin's real flights through the real pipeline.

## 5. Replay evidence

All with the default configuration (no module options), real detector and mission impact loaded.

| Scenario | Source | Result |
|---|---|---|
| Normal flight (1,267 records) | Yassin's real data | 0 detector events, **no incidents** |
| Step jump (SC-01) | Yassin's real data | R1, R5, R6 CRITICAL, impact "position may be spoofed ... near WP3 (NORTH)", R1 observed 587.96 against threshold 55 |
| Slow drift (SC-01b) | Yassin's real data | R6 |
| GPS degradation (SC-02) | Yassin's real data | R3 |
| GPS jump | synthetic recording, replay-time GPS shift | R1, R5, R6 with impact text |
| Link loss and recovery | synthetic recording with a 10 s gap, real course monitor | M4 TRIGGERED at 43.25 s, M2 at 45.25 s, both RESOLVED at 50.0 s; resolved incidents risk A = 0.1 |
| Course deviation | synthetic recordings (45 m and 150 m offsets) | M1 WARNING and CRITICAL |
| Acknowledge, decision, restart, resolution | real drift scenario in a test; live-speed replay by hand | id, acknowledgement and decision restored after a new process; incident ends RESOLVED |
| Dashboard | headless Chrome screenshots | incidents, evidence, impact sentence, map, risk, recording date shown correctly |

Resolved incidents carry no active risk (A = 0.1, no safety floor, P = 0). No duplicate TRIGGERED or RESOLVED events per alert.

## 6. Remaining limitations

1. **R7 cannot fire on live monitor data** (no roll/pitch in the feed). Reported in `/api/status`. Not faked. Needs the monitor to read ATTITUDE (SRS FR-02).
2. **R4** uses `alt_msl` as the barometric altitude (a proxy). My synthetic recordings trigger R4 because their altitudes disagree; do not use them for false-alarm claims.
3. **Impact typing** by keyword hints; R2, R4, R7 get the generic sentence (SRS FR-36).
4. **M3 and R3** can double-report one GPS problem.
5. **Risk score** is experimental; `S` is 0.
6. **Operator identity is unauthenticated**; no login. API defaults to loopback; exposing it needs a closed network.
7. **Dashboard** polls once a second; pan and zoom reset when data changes; battery unavailable.
8. **Detector and impact are pinned to one commit each.** Newer commits on their branches are not picked up automatically.
9. **Not done:** ArduPilot SITL connection, three-machine run, any real-aircraft testing, packaging.
10. **Not verifiable here:** whether Tamer has an unpushed combined tree; Belal's PR #1 is still open on GitHub.

## 7. Setup

1. Python 3.10 or newer and Node 18 or newer (Node only for the dashboard tests).
2. `pip install -r requirements.txt` (PyYAML, pymavlink, folium, fastapi, uvicorn, pytest, httpx).
3. `python run_tests.py` and check `ALL SUITES PASSED`.
4. Replay: see `README.md` ("Replay a recording"), then `python main.py --feed-dir <run>\logs`, open `/ui/?mode=live`.
5. Two-VM demo (from the SRS, **not yet tested**): ArduPlane SITL on the `uav` VM with `--out udp:<defensive VM IP>:14550`; on the defensive VM run the monitor
   (from the project root: `set PYTHONPATH=src`, then `python -m course_monitor --config examples/monitor.vm.yaml`; the config loads, verified in the 2026-11-27 audit,
   but a live run has not been done) and `python main.py --host 0.0.0.0`. Requires the VMware host network to be restored first.
   *(Correction 2026-11-27: this report first said to run the monitor "from `src`", which fails because the config path is relative to the project root.)*

## 8. Next steps

1. Connect ArduPilot SITL (`uav` VM) to the monitor, confirm `/api/status` shows records flowing and the detector's `input_gaps`, and run the four scenarios live. Needs the VMware host-only network fixed.
2. Add ATTITUDE (roll, pitch) and a barometric altitude to the monitor feed so R7 and R4 work on live data.
3. Decide the M3/R3 de-duplication policy and extend impact hints for R2, R4, R7 (or have `classify` use `rule_id`).
4. Add operator login before any shared-network use.
5. Ask Tamer for his combined tree (if any), ask Belal to merge PR #1, and ask Yassin to confirm `90e4f43` is final; re-vendor with the procedure in `vendor/VENDOR.md`.
6. Keep `python run_tests.py` green before every demo.
