# CLAUDE.md — UAV-ARES (AAST graduation project)

Read by Claude Code for anyone on the team who opens this repo. Keep it short and true; update it when something here changes.

## What this is
UAV-ARES detects attacks on a simulated fixed-wing drone (ArduPlane SITL) from its MAVLink telemetry, and shows them to an operator.
- **Ground side (VM2), read-only:** `course_monitor` → rule detector R1-R7 + ML model → mission impact → FastAPI backend → web dashboard.
- **UAV side (VM1):** SITL + MAVProxy + `ares_agent` (onboard agent). It may request **one** thing: a flight-mode change (CIRCLE / RTL / LOITER / AUTO) when the ground link is lost.

All code is in `UAV-ARES/`. Main line: branch `unified-ares-integration`.
*Update 16 Dec 2026:* branches are numbered `NN-Name` (like `06-Moth673-NewMLModel`). Newest: `09-SaifGebril` (built on `08-Moth673-IntegrationFixes`). Saif's older branches are renamed on GitHub (history kept, old names redirect): `Saif_Gebril` -> `01-SaifGebril`, `feature/uav-core-checkpoint` -> `02-SaifGebril-UavCore`, `unified-ares-integration` -> `03-SaifGebril-UnifiedIntegration` (so the main line above is now `03-SaifGebril-UnifiedIntegration`).

## Layout (`UAV-ARES/`)
| Path | What | Owner |
|---|---|---|
| `src/course_monitor/` | reads MAVLink / replays `.tlog`, rules M1-M4, writes feed files | Seif Osama |
| `vendor/ares_anomaly_detector/` | rule detector R1-R7 (copy of branch `willix_7`) | Yassin |
| `vendor/mission_impact/` | mission impact (copy of branch `Belal-Ashraf`) | Belal |
| `src/ares_backend/` | pipeline, API, snapshot for the dashboard, operator audit log | Tamer |
| `src/ares_ml/` | ML anomaly detector (kNN on 8 GPS-consistency features) | Tamer |
| `src/ares_agent/` | onboard agent (runs on VM1) | Tamer |
| `gui/` | operator dashboard (plain JS), served at `/ui/` | Ahmad |
| `docs/` | handover, audit (`FULL_CODE_AUDIT.md`), data contract, SITL guides | — |

## Commands (run from `UAV-ARES/`, Python 3.10+)
```bash
pip install -r requirements.txt -r requirements-ml.txt
python run_tests.py                     # every suite + vendor checksum; must end with ALL SUITES PASSED
PYTHONPATH=src python -m ares_backend.demo --tlog F.tlog --mission M.waypoints --speed 2 --out results/demo/run1
python main.py --feed-dir results/demo/run1/logs      # dashboard: http://127.0.0.1:8000/ui/?mode=live
PYTHONPATH=src python -m ares_ml.evaluate             # rules vs ML on the recorded scenarios
```
Check `http://127.0.0.1:8000/api/status`, or `system_status` in `/api/v1/snapshot`: detector, ML and mission impact must all be loaded.

## Rules (do not break these)
1. **Never edit `vendor/`.** Fix it in the owner's branch, then re-vendor: copy the files byte for byte, update `vendor/VENDOR.md` and `vendor/SHA256SUMS.txt`.
2. ~~**The ground side never sends anything to the aircraft.**~~ *Updated 16 Dec (team decision, GPT-01):* **The ground side never sends commands to the aircraft. The only thing it may send is the liveness heartbeat (`src/ares_backend/beacon.py`) to the onboard agent's own port, not to the autopilot.** Only `src/ares_agent/link.py` may send, and only allow-listed mode changes, SITL only, max 3 actions, 15 s cooldown. Do not add new send paths.
3. **Simulation only:** no real aircraft, no real radio, no over-the-air GPS spoofing or jamming.
4. **Git:** fetch, never merge or force-push into someone else's branch. Work on your own branch and open a PR. Do not commit flight recordings (SITL `.tlog` files; share them in the team folder), `results/ops/`, `agent_logs/` or model files (`models/*.joblib`). The small synthetic test recordings in `results/demo_tlogs/` are the only `.tlog` files kept in git.
5. **IPs and ports belong in config files** (`configs/*.yaml`, `examples/*.yaml`), never in code.
6. **Tests must really run and pass** before you hand off. Use Yassin's real flights for false-alarm checks, not the synthetic `results/demo_tlogs` (those trigger R4/R1 on purpose).
7. **Data contract:** the dashboard reads `GET /api/v1/snapshot` (`docs/DASHBOARD_DATA_CONTRACT.md`). Additive fields are fine; tell the team before renaming or removing one.
8. **Commits:** conventional subjects (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), small and one change each.

## Status (keep current)
- **Works on replay:** normal flight gives no alerts; jump fires R1+R5+R6; drift fires R6, which now stays open while the offset is held; degradation fires R3. All test suites pass.
- **Not yet proven:**
  - a full live SITL mission with detections, and the four attacks run live;
    *Update 16 Dec:* full live two-VM SITL missions flown (normal, 110 m GPS jump, 12 m/s wind + hard banking), before and after the fixes. The jump is detected in 0.5-1.0 s (R1, R6, R5, ML). Drift and degradation have not been flown live yet. Evidence: `UAV-ARES/docs/test-evidence/2026-12-16/`.
  - the agent on real SITL (does MAVProxy forward the ground heartbeat? does CIRCLE work under a spoofed GPS?);
    *Update 16 Dec:* MAVProxy's heartbeat is local to VM1, so it can never prove VM2 is alive (GPT-01). The agent now judges the link from the ground beacon. Live test 4 (GPS jump + VM2 network card really unplugged, agent `--live`): see the test evidence (FR-81).
  - false-alarm rate: the ML is trained on one ~3.5 min flight. Seif Emad's recordings will fix that.
    *Update 16 Dec:* still true; no training was done (team decision). Measured live: take-off climb false alarms (ML 2 -> 1 per flight after the cold-start fix), wind trips R2 and the ML wind feature, M1 fires at the corners of the tight demo course.
- **Known gaps:**
  - the dashboard Defense page and some panels are fake demo content;
  - roll, pitch and baro altitude are not in the live feed (R7 can't fire live; R4 is a proxy);
    *Fixed 16 Dec:* the feed and the agent now read ATTITUDE and SCALED_PRESSURE (baro calibrated once after the first 3D fix). The live false-alarm rate of R4/R7 is not measured yet.
  - one GPS problem can create two incidents (R3 + M3);
  - a GPS dropout can look like spoofing.
  - *Added 16 Dec:* wind false alarms from R2 (airspeed vs groundspeed = wind) and the ML feature `|airspeed - groundspeed|`; R6 take-off false alarm (the detector's cold start counts from the first frame); the GUI has not been reviewed line by line. Owners: Yassin (R2, R6), Tamer (ML), Ahmad (GUI).
- The details and the full bug list are in `UAV-ARES/docs/FULL_CODE_AUDIT.md` and `docs/PROJECT_STATUS_AND_HANDOVER.md`.
- *Added 16 Dec:* the review of that date, every fix and the per-owner notes are in `UAV-ARES/docs/handouts/2026-12-16/`; the SITL results are in `UAV-ARES/docs/test-evidence/2026-12-16/`.

## Changes on branch `09-SaifGebril` (16 Dec 2026)
How it was done: the code was reviewed line by line (everything except `gui/`), two external reviews (Gemini, ChatGPT) were checked claim by claim against the code (25 confirmed, 4 rejected), and every fix got a regression test (`tests/**/*_09.py`). Real ArduPlane SITL flights on the two VMs, before and after the fixes. `run_tests.py` = ALL SUITES PASSED on both VMs. `vendor/` is untouched.

**Onboard agent (`src/ares_agent`)**
- Ground link judged only from the ground beacon (`beacon.py` listener, `link.beacon_endpoint`), not from MAVProxy's local heartbeat (GPT-01).
- Safe default: `dry_run: true`; `--live` sends, `--live` + `--dry-run` = error (SRS).
- Acts only on fresh data: a recent heartbeat AND a recent position record (GPT-02).
- Detectors that keep failing = GPS trust unknown = treated as suspect, logged as `detection_degraded` (GPT-03).
- No LOITER==CIRCLE shortcut (LOITER navigates on GPS) and corrected CIRCLE wording (GPT-05/06).
- Log/disk errors are counted (`log_write_errors`), never crash the loop (GPT-07); late mode confirmations are rejected (GPT-08).
- MAVLink "unknown" values (255 / 65535) become null, like the ground feed (GPT-20); attack latch cleared on disarm and shown in the status (GEM-12).
- Loads the shared ML model file and refuses to start without it (exit 2) unless `ml.enabled: false` (FR-67); reads the baro like the ground feed. The unused option `policy.act_on_attack_with_link` was removed.

**ML (`src/ares_ml`)**: cold start counts from take-off, not process start (GPT-23); duplicate/backward timestamps are ignored (GPT-21/22); a zero threshold is rejected (GPT-24); an open alert is closed on landing (GPT-25). No training added.

**Backend (`src/ares_backend`)**
- Ground beacon sender `beacon.py` (heartbeat only; `--beacon` / `beacon:` in `backend.yaml`).
- Incident duration counted from the first trigger, not 1970 (GPT-28); severity = active severity plus a new `peak_severity` field (GPT-27); acks don't carry over to a new episode (GPT-26); resolved events keep the trigger evidence (NEW-01); the text comes from the newest episode (NEW-02).
- Per-detector error isolation, shown as dashboard warnings (GPT-10, NEW-05); reset lock (GPT-11); consistent snapshots (GPT-12); no WebSocket event loss (GPT-13) and an Origin check (GPT-32).
- Ingest: bad UTF-8 lines skipped (GPT-16), string timestamps normalised (GPT-29), NaN becomes null (GPT-30). Defaults are now 127.0.0.1 and no CORS (NEW-07). `ml.model_file` = the shared model, with its sha256 in `/api/status`.

**Course monitor (`src/course_monitor`)**: the feed carries `roll_deg`/`pitch_deg`/`yaw_deg` and `baro_alt` (SCALED_PRESSURE, calibrated once after the first 3D fix, never re-zeroed); duplicate flushes removed.

**How to run the new pieces:** VM2 `python main.py --provenance live --beacon`; VM1 `python -m ares_agent --config configs/agent.yaml` (dry-run) or `... --live`. Copy the same `models/ares_ml.joblib` to both VMs and compare `ml.model.sha256` (backend) with `detectors.ml_model.sha256` (agent).
