# UAV-ARES unified ground system

One project that runs the telemetry monitor, the anomaly detector, mission impact, the backend and the operator dashboard.

```
recording / simulator
  -> src/course_monitor        reads MAVLink, writes feed + alert files; rules M1-M4        [telemetry]
  -> src/ares_backend          tails the feed, runs the detector, adds mission impact,     [backend glue]
        |-> vendor/ares_anomaly_detector   Yassin's detector, rules R1-R7 (unchanged)
        |-> vendor/mission_impact          Belal's mission impact (unchanged)
  -> src/ares_backend/gui_api  turns alerts into dashboard incidents; operator actions
  -> gui/                      operator dashboard, served at /ui/                          [GUI]
```

`vendor/` holds teammates' code exactly as pushed (see `vendor/VENDOR.md` for branches, commits and checksums). No detection logic lives anywhere else.

## Start (from this folder)

```
python main.py --feed-dir results\demo\<run>\logs
```

Open the dashboard: <http://127.0.0.1:8000/ui/?mode=live> . Backend status page: <http://127.0.0.1:8000/> .
The detector and mission impact load by default from `vendor/`. Check `http://127.0.0.1:8000/api/status`:
`detector.loaded` and `mission_impact.loaded` must be `true`, and `detector.input_gaps` lists rules the feed cannot feed.

Options: `--feed-dir`, `--mission`, `--host`, `--port`, `--detector-src`, `--impact-src`, `--no-detector`, `--no-ml`, `--provenance demo|live`.
Live simulator telemetry uses the monitor's output folder (`results/vm/logs`, see `examples/monitor.vm.yaml`).

## Replay a recording (no simulator needed)

```
set PYTHONPATH=src
python -m ares_backend.demo --tlog <recording.tlog> --mission <mission.waypoints> --speed 2 --out results\demo\<run>
```

This replays through the course monitor into `results\demo\<run>\logs`. Point `main.py` at that folder.
Yassin's real flights (normal, step jump, slow drift, GPS degradation) are in `vendor/ares_anomaly_detector/data/processed/*.csv`.

## Tests

```
python run_tests.py          # every suite in one command (about 15 s); exit code 0 only if all pass
```

Last run (2026-11-27): detector original 16 pass; mission-impact original 15 pass; backend with the real modules 75 pass, 0 skipped;
course monitor 145 pass; dashboard 22 pass; vendored files unchanged (SHA-256). Details: `docs/ENGINEERING_COMPLETION_REPORT.md`.
(The suites run in separate processes because the monitor and backend tests each have a `conftest.py`.)

## What detects what

| Source | Rules | Notes |
|---|---|---|
| Course monitor (`src/course_monitor`) | M1 course deviation, M2 stale GPS, M3 invalid fix, M4 link loss | Always runs |
| Detector (`vendor/ares_anomaly_detector`) | R1 GPS jump, R2 speed delta, R3 GPS health, R4 vertical, R5 GPS/EKF divergence, R6 drift, R7 attitude | Runs when loaded. These are two separate components |
| ML model (`src/ares_ml`) | `ML_ANOMALY` (kNN novelty score on 8 GPS-consistency features) | Optional: `pip install -r requirements-ml.txt`, `ml:` in `configs/backend.yaml`. Trained at start-up on the normal flight(s) listed there. Dashboard shows "Detected by: ML model" and the most abnormal features in the Logs tab |

## Operator actions

Acknowledging a Warning and recording a recommendation decision are **operator records only**. They are stored in
`results/ops/operator_actions.jsonl` (append-only audit log) and restored on restart. They never send a command to the aircraft.
Critical incidents cannot be acknowledged (enforced by the backend and the dashboard). Resolved incidents accept neither.

## Experimental

- **Risk score** (`risk_assessment`) uses the dashboard's own formula `R = 0.30A + 0.30C + 0.25S + 0.15P` (checked against the dashboard's
  JavaScript on 30 input combinations). `S` (failing consistency checks) is not produced by the backend, so it is 0. Unvalidated.

## Known limitations

- **R7 (attitude) cannot fire on live monitor data.** The monitor feed has no roll or pitch, and the detector silently treats missing values as 0.
  `/api/status` reports this under `detector.input_gaps`. It works on Yassin's recorded flights, which include roll and pitch.
- **R4 (vertical)** compares GPS altitude with `alt_msl` (the EKF altitude) because there is no separate barometer field. It is a proxy.
  My synthetic test recordings have inconsistent altitudes, so R4 fires on them; use Yassin's real flights for false-alarm checks.
- **Impact sentences:** `RULE_TYPE_HINT` covers R1, R3, R5, R6 and M1-M4. R2, R4 and R7 get the generic sentence.
- **M3 and R3** overlap (both can fire for one GPS problem and give two incidents).
- **Battery** is not in the telemetry feed and shows `--`. A flight mode the monitor cannot name appears as `MODE(0x...)`.
- **Dashboard:** live mode polls once a second. Pan and zoom reset when the data changes.
- **Dashboard placeholder content (found in the 2026-11-27 audit):** the *Defense* page (a fixed R01-R16 table, all "Active", and statements about an onboard arbiter),
  the summary-card sparklines, the *Analytics* page when no incident is selected, parts of the *UAVs* page and the "Photo Record" panel in incident details are
  fixed demo content, not backend data. The incident queue, evidence, risk score, impact text, map, flight status and operator actions are real backend data.
  See `docs/FULL_CODE_AUDIT.md` (G-01 to G-06) before presenting those pages.
- **A failed detector load** is now printed as `NOT LOADED (...)` in the startup banner and reported in the snapshot as `system_status` (`ok: false` plus plain-sentence `warnings`) since branch 08. The dashboard shows it as a red/amber bar under the top bar (`gui/src/dashboard/components/system_status_bar.js`). See `docs/FULL_CODE_AUDIT.md` (B-01).
- **Operator identity** is not authenticated: the audit log records the id the dashboard sends.
- **Network:** the shipped config binds to this machine only (`127.0.0.1`) with no cross-origin access. For the VM demo use
  `python main.py --host 0.0.0.0` on a trusted, closed network only (there is no login).
- **Simulator:** not yet connected. Current inputs are replay recordings and the synthetic UDP sender (`tools/simulate_udp.py`).
- **Real aircraft:** nothing here has been validated for real flight.

## Documents

- `docs/ENGINEERING_COMPLETION_REPORT.md`: architecture, pipelines, test and replay evidence.
- `docs/DETECTION_ENGINE_INVESTIGATION.md`: who owns what, where the code was, and how it was verified.
- `docs/PROJECT_CONTEXT.md`: short context for a new session.
- `docs/DASHBOARD_DATA_CONTRACT.md`: the dashboard's own data contract.
- `vendor/VENDOR.md`: provenance of the teammates' components.
