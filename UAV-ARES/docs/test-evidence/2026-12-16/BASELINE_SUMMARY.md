# SITL baseline, 2026-12-16 (branch 09 = 08 @ 7e7011b, before any fix)

Setup: real ArduPlane SITL 4.6.0-beta1 on VM1 (.136), MAVProxy --out to VM2 (.137) UDP 14550 + agent (dry-run) on VM1.
Ground on VM2: course_monitor (examples/monitor.vm.yaml) + backend (main.py --provenance live).
Mission: examples/demo_course.waypoints (takeoff 60 m + ~320 x 220 m rectangle). ML: kNN trained on 1 normal flight (854 frames).
Driver: sitl_driver.py (mission upload, arm, AUTO, scripted events). t = 0 is scenario_start (20 s after climbing past 40 m).
Raw data: one folder per test (vm1/ = tlog, timeline, agent logs, CPU/RAM; vm2/ = monitor feed, API status, snapshot, alerts, CPU/RAM). summary.json per test.
Note: the SITL .tlog/.BIN files must NOT be committed (repo rule 4); keep them in the team folder.

| | Test 1 normal | Test 2 GPS jump (110 m, 40 s) | Test 3 wind 12 m/s + turbulence, then hard banking |
|---|---|---|---|
| Attack alerts expected | 0 | yes | 0 |
| Takeoff-climb false positives | ML x2, R6 x1 | ML x2 | ML x2, R6 x1 |
| Rule alerts in scenario | none | R1 0.5 s, R6 0.74 s, R5 1.0 s (all CRITICAL) | R1 CRIT x2, R2 x4 (2 CRIT), R5 WARN, R6 WARN, all during the wind |
| ML in scenario | none | 1.0 s, CRITICAL | CRITICAL during the wind (17 events) + CRITICAL in the banking |
| M1 course deviation | 10 (the course is too tight for a plane) | 9 | 6 |
| Agent (dry-run) | R6 at takeoff -> attack_suspected, link ok -> report only; latch kept attack_active 5 min | detected; report only | R6 at takeoff -> attack_suspected |
| Records / bad lines | 875 / 0 | 797 / 0 | 823 / 0 |

Key findings:
1. Detection works: a GPS jump is caught by 3 rules + ML in 0.5-1.0 s (SRS: within 2 s).
2. Every flight raises 2 ML false positives in the takeoff climb (deterministic): the ML cold start runs from process start, not from takeoff (GPT-23). R6 adds one in 2 of 3 flights (vendor cold start).
3. Wind is the big false-positive source: R2 (airspeed vs groundspeed) and the ML feature |airspeed - groundspeed| measure wind, not spoofing, so a 12 m/s wind looks like an attack. R1/R5/R6 also fired in the turbulent wind.
4. Sharp maneuver: only the ML fired (trained on 1 flight, has never seen hard banking).
5. Display bugs seen live: incident duration counted from 1970 (GPT-28); RESOLVED text overwrites the evidence (NEW-01).

CPU (avg): arduplane ~11 %, MAVProxy ~10 %, agent ~5 % (VM1); backend ~4 %, monitor ~2 % (VM2).
