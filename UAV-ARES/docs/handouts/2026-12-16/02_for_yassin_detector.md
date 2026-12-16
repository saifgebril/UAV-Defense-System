# For Yassin: rule detector findings (branch 09-SaifGebril, 16 Dec 2026)

Your code in `vendor/ares_anomaly_detector` was **not edited** (repo rule 1, the checksum test still passes). These are things we saw while flying real ArduPlane SITL missions (VM1 SITL -> VM2 ground) and while reviewing the code. Please fix them on `willix_7`, then we re-vendor.

## What works well
A 110 m GPS jump is caught in under 1 second: R1 at 0.5 s, R6 at 0.74 s, R5 at 1.0 s, all CRITICAL. The SRS asks for 2 s, so detection itself is solid.

## Issues (most important first)
| ID | Problem | Evidence | Suggestion |
|---|---|---|---|
| V-1 | **R2 fires on wind.** It compares airspeed with groundspeed, and that difference is the wind. A 12 m/s wind trips it by design. | Wind test: R2 fired 4 times, 2 of them CRITICAL. Nothing else was going on. | Don't treat a steady airspeed/groundspeed gap as an anomaly. Look at sudden changes of the gap instead, or subtract an estimated wind. |
| V-2 | **Cold start runs from the first frame, not from take-off.** The ground station is up long before arming, so the 10 s window is long over by take-off and the climb gets scored. | `detection.py` sets `start_time_s` on the first processed frame. In 2 of 3 flights we got an R6 false alarm during the climb. | Start the cold-start window when the aircraft becomes armed AND above `min_airborne_alt_m`, and reset it when it lands. We did exactly this in the ML detector (`src/ares_ml/features.py`); feel free to copy the idea. |
| V-3 | R1, R5 and R6 also fired during turbulent wind (12 m/s, turbulence 4). | Wind test. | We haven't pinned this down. It could be thresholds or SITL turbulence noise. Worth replaying the wind tlog with your thresholds. |
| V-4 | A plain GPS dropout can look like spoofing (R5/R6 say "spoofing"). | Old audit finding D-04. We didn't reproduce it this time. | Check for stale/no-fix GPS before calling it spoofing. |

## New inputs you now get (no change needed from you)
The ground feed and the onboard agent now carry `roll_deg` and `pitch_deg` (from ATTITUDE) and `baro_alt` (from SCALED_PRESSURE, calibrated once against the EKF altitude after the first 3D fix, never re-zeroed). So **R7 and R4 now run on real data for the first time**. Please keep an eye on their false-alarm rate; they were never tested live before.

Data: `UAV-ARES/results/sitl_baseline_2026-12-16/` and `sitl_after_2026-12-16/` (alerts, snapshots, timelines). The flight logs (.tlog) are not in git; ask Saif for them.

## Update 17 Dec 2026 (after-tests)
All four after-flights are in `docs/test-evidence/2026-12-16/BEFORE_AFTER.md`.
- V-2 got worse in the after-flights: the R6 take-off false alarm now shows up in **every** flight (4 of 4). It is also what makes the onboard agent log `attack_suspected` before the scenario starts.
- Jump detection after the fixes: R1 0.5 s, R5 1.0 s (same as before), R6 1.74 s (0.74 s before, one run each, so possibly noise).
- V-1 unchanged: the wind test again gave R2 x4 (airspeed-groundspeed delta 9.5-13.9 m/s).
- **V-6 (new): R7 fires on a normal hard bank.** With roll now in the feed, R7 raised 2 warnings in the wind/banking test ("roll 66.0 deg > 65.0 deg", "65.1 deg"). Nothing was attacked. Suggestion: a higher limit for a fixed-wing plane, or require the roll to stay over the limit for a few seconds.
