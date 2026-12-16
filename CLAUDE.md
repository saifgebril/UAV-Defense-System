# CLAUDE.md — UAV-ARES (AAST graduation project)

Read by Claude Code for anyone on the team who opens this repo. Keep it short and true; update it when something here changes.

## What this is
UAV-ARES detects attacks on a simulated fixed-wing drone (ArduPlane SITL) from its MAVLink telemetry, and shows them to an operator.
- **Ground side (VM2), read-only:** `course_monitor` → rule detector R1-R7 + ML model → mission impact → FastAPI backend → web dashboard.
- **UAV side (VM1):** SITL + MAVProxy + `ares_agent` (onboard agent). It may request **one** thing: a flight-mode change (CIRCLE / RTL / LOITER / AUTO) when the ground link is lost.

All code is in `UAV-ARES/`. Main line: branch `unified-ares-integration`.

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
2. **The ground side never sends anything to the aircraft.** Only `src/ares_agent/link.py` may send, and only allow-listed mode changes, SITL only, max 3 actions, 15 s cooldown. Do not add new send paths.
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
  - the agent on real SITL (does MAVProxy forward the ground heartbeat? does CIRCLE work under a spoofed GPS?);
  - false-alarm rate: the ML is trained on one ~3.5 min flight. Seif Emad's recordings will fix that.
- **Known gaps:**
  - the dashboard Defense page and some panels are fake demo content;
  - the dashboard does not yet show `system_status` warnings;
  - roll, pitch and baro altitude are not in the live feed (R7 can't fire live; R4 is a proxy);
  - one GPS problem can create two incidents (R3 + M3);
  - a GPS dropout can look like spoofing.
- The details and the full bug list are in `UAV-ARES/docs/FULL_CODE_AUDIT.md` and `docs/PROJECT_STATUS_AND_HANDOVER.md`.
