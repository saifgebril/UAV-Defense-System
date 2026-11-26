# UAV-ARES project context (read first)

**What it is:** ground-side, read-only monitoring and decision support for an ArduPlane UAV (graduation project). It never commands the aircraft.
**Where:** `D:\VMware WorkStation\VM_shared_Folder\UAV_Project\UAV-ARES` (originals untouched in `..\UAV-Defense-Ubuntu-*`).
**Stage (2026-11-27):** integrated and verified on **replay**. Not connected to the simulator. Not validated for real flight.

## Pipeline
`.tlog/UDP -> src/course_monitor (rules M1-M4) -> feed files -> src/ares_backend (DetectorAdapter -> vendor detector R1-R7; ImpactAdapter -> vendor mission impact)
-> gui_api.py (incidents, operator audit log) -> /api/v1/snapshot -> gui/ (dashboard at /ui/?mode=live)`

## Components and owners
- Telemetry monitor: `src/course_monitor`.
- Detector: `vendor/ares_anomaly_detector` = Yassin, branch `willix_7` @ `90e4f43`. **Unchanged.**
- Mission impact: `vendor/mission_impact` = Belal, branch `Belal-Ashraf` @ `ec83508`. **Unchanged.** (PR #1 still open on GitHub.)
- Backend glue: Tamer (`src/ares_backend`: adapters, pipeline, store, API). Dashboard adapter `gui_api.py`, `main.py`, `run_tests.py`: new.
- GitHub repo: `saifgebril/UAV-Defense-System` (old name `UAV-Defense-Ubuntu`). The detector was never merged into Tamer's branch; Tamer pushed only the loading code.

## Commands
```
python run_tests.py                                   # all suites; must print ALL SUITES PASSED
python main.py --feed-dir results\demo\<run>\logs     # then open http://127.0.0.1:8000/ui/?mode=live
set PYTHONPATH=src & python -m ares_backend.demo --tlog <file.tlog> --mission <wp> --out results\demo\<run>
```
Status API: `/api/status` (`detector.loaded`, `mission_impact.loaded`, `detector.input_gaps`).

## Rules for this project
- Do not edit `vendor/`. Re-vendor from the owner's branch, update `vendor/VENDOR.md` and `SHA256SUMS.txt`.
- No flight commands, no failsafe changes. Operator acknowledgements and decisions are records only.
- Tests must really run. Use Yassin's real flights (`vendor/.../data/processed`) for false-alarm checks, not synthetic recordings.
- No git commit, push, branch change or remote change without approval. The local folders have no `.git`.

## Known limitations (details in `docs/ENGINEERING_COMPLETION_REPORT.md`)
R7 cannot fire on live feed data (no roll/pitch); R4 uses `alt_msl` as the barometric proxy; impact hints missing for R2/R4/R7; M3 and R3 overlap;
risk score experimental; operator id unauthenticated; API loopback by default; battery unavailable; simulator not connected.

## Next task
Connect ArduPilot SITL on the `uav` VM (needs the VMware host-only network restored; VMs `192.168.94.136` and `.137` were not reachable from Windows),
run the four scenarios live, then add roll, pitch and a barometric altitude to the monitor feed.

## Audit (2026-11-27): read before changing anything
`docs/FULL_CODE_AUDIT.md` lists confirmed defects with files and fixes, and what is unverified. Highest priority: a failed detector load is invisible on the dashboard (B-01);
the dashboard's Defense page and several panels are fixed demo content (G-01 to G-05). Experiments to reproduce each finding: `docs/audit_repro/`.
`docs/PROFESSOR_MEETING_REPORT.md` is the explanation for the supervisor, with tested demo commands. Demo data: `results/demo_real/` (Yassin's real flights as feeds) and `results/demo_tlogs/` (synthetic recordings; with the detector on they trigger R4/R1 by construction, so use `--no-detector` with them).

## Other documents
`docs/ENGINEERING_COMPLETION_REPORT.md`, `docs/DETECTION_ENGINE_INVESTIGATION.md`, `vendor/VENDOR.md`, `README.md`, `..\integration-notes\` (earlier analysis of the original packages).
