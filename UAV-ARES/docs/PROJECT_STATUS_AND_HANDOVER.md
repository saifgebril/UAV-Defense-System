# UAV-ARES: what was done, fixed, integrated, what is missing, what is still wrong

Date: 2026-11-27. Branch: `unified-ares-integration`. Folder in this repo: `UAV-ARES/`.
Companion documents (same folder `UAV-ARES/docs/`): `PROFESSOR_MEETING_REPORT.md` (for the supervisor), `FULL_CODE_AUDIT.md` (bugs with files and fixes), `SITL_TEST_FLIGHT_GUIDE.md` and `TOMORROW_RUNBOOK.md` (how to run the simulator test), `ENGINEERING_COMPLETION_REPORT.md`, `DETECTION_ENGINE_INVESTIGATION.md`.

**One-line status:** the system works end to end on replayed data with everything integrated and 273 automated tests passing. Live telemetry from the ArduPlane simulator reaches the ground system and is displayed, but a full simulated flight with detections has **not yet been completed or verified**. Nothing has been tested on a real aircraft.

---

## 1. What the project is
UAV-ARES is a ground-side, **read-only** monitor for one ArduPlane UAV: it reads MAVLink telemetry, runs anomaly detection (GPS spoofing, drift, degradation, link loss), relates each alert to the mission, shows it on a dashboard, and records operator acknowledgements in an audit log. It never sends commands to the aircraft (verified by searching all runtime code; the only sender is the test tool `tools/simulate_udp.py`).

## 2. What was integrated
Three teammates' separate work was merged into one runnable project without editing their code:

| Part | Owner | Source | How it is included |
|---|---|---|---|
| Telemetry monitor, rules M1-M4, replay | Seif Osama | `src/course_monitor` | native |
| Anomaly detector R1-R7 | Yassin Walid | branch `willix_7` @ `90e4f43` | copied unchanged into `vendor/ares_anomaly_detector`, SHA-256 checked |
| Mission impact | Belal Ashraf | branch `Belal-Ashraf` @ `ec83508` (PR #1 still open) | copied unchanged into `vendor/mission_impact`, SHA-256 checked |
| Backend (pipeline, API, state) | Tamer | `src/ares_backend` | native |
| Dashboard | Ahmad Sherif | `gui/` | native, small changes to read live data |

Pipeline: `.tlog / UDP -> course_monitor -> feed files -> backend (detector + mission impact) -> incidents + risk score -> /api/v1/snapshot -> dashboard -> operator acknowledge/decision -> audit log`.

## 3. What was done / fixed in this work
- **Detector and mission impact actually loaded.** Earlier, the detector was never merged into the shared branch (only loading glue was). Both are now vendored byte-identical (31 files, checksum-verified) and loaded by default.
- **Timeline fix:** the detector stamps alerts with wall-clock time; the adapter re-stamps them with the telemetry record's time so replays line up.
- **GUI adapter (`gui_api.py`):** turns events into incidents (grouped per rule), evidence, an experimental risk score (formula ported from the dashboard and checked on 30 input combinations), vehicle state and map data, and implements operator acknowledge/decision with an append-only audit log that survives restarts. CRITICAL and RESOLVED incidents refuse acknowledgement (HTTP 409).
- **Dashboard:** polls `/api/v1/snapshot` every second, redraws on change, sends operator actions to the backend, shows DISCONNECTED on outage, centers the map on the data, hides the demo bar in live mode, shows battery as unavailable.
- **One-command launcher `main.py` and test runner `run_tests.py`** (5 suites + checksum check, exit code 1 on failure).
- **Docs corrected:** wrong monitor start command, stale early notes marked historical, README limitations added.
- **Code audit:** read-only review of every component with 12 reproducing experiments (`docs/audit_repro/`).
- **Real replays verified:** Yassin's recordings through the full pipeline: normal flight gives no incidents; step jump gives R1+R5+R6; slow drift gives R6; GPS degradation gives R3. Real-browser click test of Acknowledge/Approve passed.

## 4. Test evidence (run 2026-11-27)
`python run_tests.py`: detector 16, mission impact 15, backend 75, monitor 145, dashboard (Node) 22, vendored files unchanged. Total 273 plus checksum check, exit code 0. Also run on the defensive VM with `--quick` (Node skipped): 251 passed.
**What this does not prove:** accuracy on other flights or real attacks, behaviour over long runs, the dashboard's appearance (no automated browser test).

## 5. Simulator (SITL) session, 2026-11-27: honest result
Done on the two VMware VMs (both on VMnet8; they ping each other):
- Defensive VM `192.168.94.137`: project copied to `~/UAV-ARES`, Python environment installed **offline** (the VM has no internet; packages were downloaded on the Windows host), tests pass, monitor and backend started, `detector.loaded` and `mission_impact.loaded` both true.
- UAV VM `192.168.94.136`: ArduPilot 4.6.0-beta1 SITL started with `--out=udp:192.168.94.137:14550`.
- **Verified:** telemetry reaches the monitor and backend (273 records, last one 0.13 s old); the aircraft was shown at its home position, armed, mode RTL, no incidents.
- **Not verified:** a mission flight (`wp load` + `mode auto`) and the detector's reaction on live data. That was the next step when the session ended.

## 6. What is still missing (not implemented)
- A completed, observed SITL flight with all four scenarios (normal, GPS jump, degradation, link loss) run live.
- Roll, pitch and barometric altitude in the live feed (so R7 and a true R4 can work).
- Operator login and a tamper-evident audit log.
- Replacing dashboard placeholder content.
- Impact sentences for R2, R4, R7 (they get a generic sentence).
- The AI-assisted layer from the SRS (detection today is rule-based only).
- Real-aircraft testing (a separate, risk-controlled activity; not part of this work).
- SRS success criteria S7 (a second person runs the demo) and S8 (three-laptop configuration).

## 7. Problems still there (full list with files: `docs/FULL_CODE_AUDIT.md`)
**High**
1. A failed detector load is invisible on the dashboard and the console banner still says "enabled"; only `/api/status` shows it. (It does load by default.)
2. The dashboard's **Defense page is fake**: a static R01-R16 "Active" table describing a different design, with rule numbers that clash with R1-R7. Also fixed demo content: summary-card trend lines, the Analytics default score, UAVs page text, the Photo Record panel.

**Medium**
- A GPS dropout (stale raw GPS) can be reported as CRITICAL "spoofing" (R5/R6). Unverified on the simulator.
- Unknown GPS fix/satellite values count as healthy, so R3 stays silent.
- One GPS problem can create two incidents (R3 from the detector and M3 from the monitor).
- One malformed event can lose later alerts; a NaN timestamp makes the snapshot endpoint return 500; very long incidents lose their start.
- The reset endpoint accepts a request from another website (CSRF-style); the operator id is the fixed placeholder `operator_alpha`; the audit file is plain text.
- R7 cannot work on live monitor data; R4 uses the EKF altitude as a stand-in for barometric altitude.
- The risk score is experimental (the "consistency" term is always 0).
- Only one real normal flight exists for calibration; attacks in the evidence were injected by software.
- The small demo mission rectangle may cause M1 course-deviation warnings on a real fixed-wing turn radius (to be observed).

**Practical notes**
- Synthetic recordings in `results/demo_tlogs` raise false R4/R1 alerts with the detector on; use Yassin's real feeds (`results/demo_real`) for detection demos, or `--no-detector` with the synthetic ones.
- Do not run the older `start_listener.sh` and the UAV-ARES monitor together: both use UDP 14550.
- The Windows host cannot reach the VMs (its host-only adapter is missing), so open the dashboard in a browser inside the defensive VM.

## 8. Suggested next steps
1. Finish the simulated flight: load the mission, `mode auto`, record what the monitor and detector do; then run the GPS-jump, degradation and link-loss experiments one at a time (parameter names differ by ArduPilot version).
2. Fix the high-priority items (detector status visible on the dashboard, remove or label placeholder pages), harden ingest against malformed events, protect the reset endpoint.
3. Add roll, pitch and barometer to the monitor feed.
4. Decide how stale or missing GPS should be attributed (dropout versus spoofing).
5. Add automated browser tests; prepare the scripted demonstration and the three-machine configuration.

## 9. How to run
- Tests: `python run_tests.py`
- Replay demo: `python main.py --feed-dir results\demo_real\sc01_step_jump\logs`, then open `http://127.0.0.1:8000/ui/?mode=live`
- Simulator run: see `docs/TOMORROW_RUNBOOK.md`
- Install: `pip install -r requirements.txt` (Python 3.10+; Node 18+ only for the dashboard tests)
