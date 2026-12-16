# Team summary: branch 09-SaifGebril (16-17 Dec 2026)

From Saif. Short version first, details in the per-person handouts next to this file.

## What this branch is
`09-SaifGebril` is built on Tamer's `08-Moth673-IntegrationFixes` (7e7011b). It contains:
- a line-by-line review of everything except `gui/`
- the Gemini and ChatGPT reviews checked claim by claim against the code (25 confirmed, 4 rejected)
- a fix plus a regression test for every confirmed bug (test files end in `_09.py`)
- real ArduPlane SITL flights on the two VMs, before and after the fixes

`run_tests.py` = ALL SUITES PASSED on both VMs. `vendor/` was not touched (checksum test passes). No ML training was done (team decision).

Full change list: the "Changes on branch 09-SaifGebril" section in the root `CLAUDE.md`.

## Results in one table
Evidence: `UAV-ARES/docs/test-evidence/2026-12-16/BEFORE_AFTER.md`.

| What | Before | After |
|---|---|---|
| 110 m GPS jump detected (R1 / R5 / ML) | 0.5 / 1.0 / 1.0 s | 0.5 / 1.0 / 1.0 s |
| ML false alarms in the take-off climb | 2 per flight | 1 per flight |
| R6 false alarm in the take-off climb | yes | still yes, every flight (vendor cold start) |
| Wind 12 m/s + hard banking, no attack | ML, R2, R1, R5, R6 fire | same, plus R7 at 66 deg roll (R7 is live now) |
| Agent under GPS spoofing + ground link really cut (FR-81) | never tested live | CIRCLE sent and confirmed in 0.02 s, 5 s after the cut |
| Corrupt feed lines | 0 | 0 |

So detection was already fast and stays the same. The agent now actually works live, and that is the big change. Wind false alarms are **not** fixed. That needs detector tuning and ML work (see Yassin's and Tamer's handouts).

## The bug the live test caught
On the first live run of test 4, every CIRCLE command failed with "no mode called CIRCLE". The agent had locked onto MAVProxy's own GCS heartbeat (sysid 255) instead of the aircraft. All unit tests passed because they use a fake link. It's fixed now (`link.py` targets the first aircraft heartbeat), and the second live run worked. Lesson for all of us: passing unit tests don't prove the agent works on real SITL.

## What I need from each of you
| Who | Read | Action |
|---|---|---|
| Tamer | `04_for_tamer_backend_ml_agent.md` | Review branch 09 as a PR (most of the changes are in your modules). Look at the ML wind feature. |
| Yassin | `02_for_yassin_detector.md` | R2 wind false alarm, R6 take-off cold start, R7 roll threshold. Fix on `willix_7`, and we re-vendor. |
| Belal | `03_for_belal_mission_impact.md` | Impact templates for R2, R4, R7, drift and ML. |
| Ahmad | `05_for_ahmad_dashboard.md` | No GUI code changed. New additive snapshot fields to show if you want. |
| Everyone | this file | OK (or objections) before branch 09 goes to `main` as a PR |

## How to run the new pieces
- VM2 (ground): `python main.py --provenance live --beacon`. The beacon sends only a heartbeat to the agent's own port, never commands.
- VM1 (agent): `python -m ares_agent --config configs/agent.yaml` runs in dry-run (the default now). Add `--live` to really send mode changes (SITL only).
- Both sides must use the same `models/ares_ml.joblib`. Compare the sha256 shown by the backend status and the agent status.

## Branch renames
My older branches were renamed on GitHub to match the numbering (history kept, the old names redirect on GitHub):

| Old | New |
|---|---|
| `Saif_Gebril` | `01-SaifGebril` |
| `feature/uav-core-checkpoint` | `02-SaifGebril-UavCore` |
| `unified-ares-integration` | `03-SaifGebril-UnifiedIntegration` |

PR #3 (08 into the old `unified-ares-integration`) follows the rename automatically. If you have one of these branches checked out locally, run this once:
```bash
git fetch origin --prune
git branch -m unified-ares-integration 03-SaifGebril-UnifiedIntegration
git branch -u origin/03-SaifGebril-UnifiedIntegration 03-SaifGebril-UnifiedIntegration
```
(Replace the names with your branch's old and new name.)

## Not done yet
- Drift and degradation attacks have not been flown live (only the GPS jump).
- The GUI has not been reviewed line by line yet.
- The false-alarm rate is still measured on few flights, and the ML is still trained on one 3.5 min calm flight.
