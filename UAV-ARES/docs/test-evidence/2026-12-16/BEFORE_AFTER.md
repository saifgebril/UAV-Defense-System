# SITL before/after: branch 09-SaifGebril

Baseline = code from `08-Moth673-IntegrationFixes` (7e7011b), flown 16 Dec 2026.
After = the same code plus the 09 fixes. Tests 1-2 were flown 16 Dec 20:32. The laptop shut down during test 3, so tests 3-4 were flown 17 Dec 01:19.
Setup: ArduPlane SITL + MAVProxy + onboard agent on VM1, ground backend (course monitor + detectors + ML) on VM2. Same 7-waypoint mission and the same scenario script (`sitl_driver.py`) in both phases. The ML model is unchanged (kNN from `normal_flight_01.csv`; no retraining by decision).

Per-test files are in `baseline/` and `after/`: `summary.json`, `timeline.jsonl`, `agent_decisions.jsonl`, `alerts.json`. Raw `.tlog`/`.BIN` stay out of git.

## The four tests

| # | Test | What happens |
|---|---|---|
| 1 | normal | AUTO mission, no attack |
| 2 | abnormal | GPS jump (`SIM_GPS1_GLTCH_X`) for 40 s |
| 3 | falsepos | 12 m/s wind gust (45 s), then a sharp banking maneuver (12 s). No attack. |
| 4 | agentlive | GPS jump for 100 s. 15 s in, the host unplugs VM2's network card for 45 s (real ground-link loss). Agent in `--live`, beacon on. New test, no baseline. |

## Alert counts in flight (ground backend)

| Rule | normal before / after | abnormal before / after | falsepos before / after |
|---|---|---|---|
| ML_ANOMALY | 2 / 1 | 6 / 5 | 4 / 3 |
| R1_KINEMATIC | - | 2 / 2 | 2 / 2 |
| R2_SPEED_DELTA | - | - | 4 / 4 |
| R5_GPS_EKF_DIV | - | 2 / 2 | 1 / 1 |
| R6_DRIFT | 1 / 1 | 1 / 2 | 2 / 2 |
| R7_ATTITUDE (new feed data) | - | - | - / 2 |
| M1_COURSE_DEVIATION | 10 / 10 | 9 / 9 | 6 / 6 |

M2 (GPS stale) and M4 (link loss) after SITL stops are shutdown artifacts. They are left out in both phases.

## Time to detect the GPS jump (test 2)

| Rule | Before | After |
|---|---|---|
| R1_KINEMATIC | 0.5 s | 0.5 s |
| R5_GPS_EKF_DIV | 1.0 s | 1.0 s |
| ML_ANOMALY | 1.0 s | 1.0 s |
| R6_DRIFT | 0.74 s | 1.74 s |

## Test 4: agent under spoofing + real link loss (SRS FR-81)

| Time (17 Dec) | Event |
|---|---|
| 01:25:37 | GPS jump starts |
| 01:26:08 | VM2 network unplugged |
| 01:26:13 | agent `link_lost` (GCS heartbeat age 5.0 s) |
| 01:26:13 | decision CIRCLE, kind `link_lost_gps_attack`, outcome `sent` (aircraft was in RTL after the mission ended) |
| 01:26:13 | `mode_change_confirmed` CIRCLE, 0.02 s after sending |
| 01:26:53 | network replugged. At 01:26:56 the agent logs `link_restored` and does not undo its own change (the operator decides). |

The ground backend also raised M4_LINK_LOSS and M2_GPS_STALE while VM2 was cut off, as it should.

The same CIRCLE request shows up a second time in the same tick with outcome `blocked`, `blocked_by: cooldown`. Only one command went out, and the cooldown rail stopped the repeat.

**Run 1 of test 4, before the NEW-08 fix** (`after/agentlive_run1_found_bug_NEW-08/`): 3 sends failed with `LinkError: this vehicle has no mode called CIRCLE`. The agent had locked onto MAVProxy's GCS heartbeat (sysid 255) instead of the aircraft. After that, `cooldown` blocked 3 decisions and `max_actions_reached` blocked 2. The aircraft never changed mode. `link.py` now targets the first aircraft heartbeat, and run 2 above is the fixed result.

## What changed, read honestly

- **Detection speed:** unchanged for R1, R5 and ML. R6 was 1 s slower in this run (a single run, so this may be noise).
- **Takeoff false positives:** ML went from 2 to 1 per flight. The R6 takeoff alert is still there in every flight (vendor detector cold start). It is also the only thing that raises the agent's `attack_suspected` in tests 1 and 3, before the scenario even starts.
- **Wind false positives are NOT fixed.** Test 3 still raises ML (score 10.9 vs. limit 0.63), R2 x4 and R6 during the gust. The new R7_ATTITUDE adds 2 warnings when the roll passes 65 deg. The fix belongs to detector tuning and retraining (Tamer / Yassin), which is outside branch 09.
- **Agent CPU on VM1:** average went from 5.0 % to 5.3-6.8 %, and the peak went from about 61 % to 82-100 % of one core. The `python` row covers every python process on VM1, so the agent and the test driver are counted together. RAM is unchanged at about 142 MB. The cause of the higher peak is not verified.
- **Feed integrity:** 0 bad lines in every run. Record counts match within 1 % for the same scenario.
