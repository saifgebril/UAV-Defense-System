# ARES Disruptor — Anomaly Detection Module

Telemetry-based cyber-physical anomaly detection engine for **ArduPlane (fixed-wing SITL)** under the **ARES Disruptor** graduation project.

> **Read-Only Contract:** This module strictly observes MAVLink/CSV telemetry and emits structured JSON alerts. It never sends flight commands or modifies autopilot state.

## Execution Pipeline Order (Run from repo root)

```bash
python3 ares_anomaly_detector/src/telemetry_reader.py
python3 ares_anomaly_detector/src/baseline.py
python3 ares_anomaly_detector/src/run_detection.py
python3 ares_anomaly_detector/src/inject_sc01.py
python3 ares_anomaly_detector/src/inject_sc01b_drift.py
python3 ares_anomaly_detector/src/inject_sc02_gps_health.py
python3 ares_anomaly_detector/src/evaluate_sc01.py
python3 ares_anomaly_detector/src/sweep_jumps.py
python3 ares_anomaly_detector/src/sweep_drift.py
python3 -m pytest ares_anomaly_detector/tests/ -v
```

## Calibrated Rules (`thresholds/plane.yaml`)

- **Flight Guards:** 10.0 s start-up cold start (from the first frame); sensor rules require `is_armed == 1`; aerodynamic rules (R1/R2/R6/R7) require armed, `alt_relative >= 5.0 m` **and 10.0 s since becoming airborne** (`takeoff_settle_s`, V-2: restarts after every landing; landing resolves open flight alerts). A frame with no usable time raises `InvalidFrameError` (D-05). Time stepping backwards (VM clock/NTP) or no frame for > 3.0 s (`max_frame_gap_s`) restarts the R1/R6 references instead of being read as a jump. Raw GPS older than 2.0 s (`raw_gps_age_s`) is a dropout, not spoofing (D-04).
- **R1_KINEMATIC:** implied GPS speed Δd/Δt **minus groundspeed**. Warn > 48.0 m/s (persist 2), Crit ≥ 55.0 m/s. A skipped/repeated GPS sample (two 5 Hz streams beating) only doubles the implied speed, so it stays far below. With `raw_gps_time_s` (GPS_RAW_INT.time_usec) Δt is the receiver's own sample time.
- **R2_SPEED_DELTA:** with heading + EKF velocity (`vx`,`vy`,`yaw_deg`/`heading`) the wind vector is estimated (EMA, 20 s) and only the sudden departure from it is scored, > 8.0 m/s Warn / > 14.0 m/s Crit (persist 5) (V-1: steady wind no longer alarms). Without those fields: the old |V_air − V_ground| check.
- **R3_GPS_HEALTH:** fix < 3, sats < 6, eph > 3.0 m, **unknown health** (D-02), **no raw position / 0,0** (D-01, D-03) or **stale raw GPS** (D-04, CRITICAL after 5 s) (persist 3, clear 5). The description lists the reasons. Sentinels guarded (sats 255, eph ≥ 655).
- **R4_VERTICAL:** vertical rate of `alt_rel` **over 1 s** (`rate_window_s`) > 15.0 m/s Warn (turbulence-4 storm peaks 13.9 m/s, real motion: VFR_HUD agrees); |gps_alt − baro_alt| > 25.0 m Crit (persist 2, clear 5).
- **R5_GPS_EKF_DIV:** haversine raw GPS vs EKF fused, raw position projected forward by its age (`vx·age`, `vy·age`). Warn > 25.0 m, Crit > 35.0 m (persist 3). Runs only when both positions are valid and the raw fix is fresh.
- **R6_DRIFT:** two signals under one rule. (a) *Rate:* 5.0 s window, GPS displacement **vector** vs the integral of EKF velocity, corrected for GPS latency (`gps_lag_s` 0.45 s, fitted on the dataset: the raw fix trails the EKF, which in hard turns looked like a 5 m/s drift) (falls back to chord vs mean groundspeed without `vx`,`vy`), > 4.5 m/s Warn / > 7.0 m/s Crit, persist 6 (V-3: turns no longer read as drift). (b) *Held-offset latch:* cumulative GPS displacement minus the integral of EKF velocity: the standing spoof offset (> 50.0 m Warn / > 90.0 m Crit), so a **held** offset stays detected until removed. Resolves only when the rate is normal **and** the gap is < 25.0 m. Skips (and clears its window) while raw GPS is missing or stale.
- **R7_ATTITUDE:** |roll| > 72.0° Warn / 80.0° Crit; |pitch| > 45.0° Warn / 60.0° Crit (persist 5 = 1 s, clear 5). Calibrated on the SITL dataset: gusts reach 68° roll for ≤ 0.6 s. Stands down when the feed has no roll/pitch.

## Verified Benchmark Performance (`normal_flight_01.csv`, 1,267 frames, 316.56s)

| Scenario | Window | Detected | TTD | In-Attack Rules | Pre-Attack FAR | Post-DeInj |
|---|---|---|---|---|---|---|
| Normal Flight | Full flight | N/A | N/A | None | 0.00 /hr | 0 |
| SC-01 (Step Jump) | 140.1s-155.1s | YES | 0.00s | R1, R5, R6 | 0.00 /hr | 1 |
| SC-01b (Slow Drift) | 140.1s-325.1s | YES | 6.74s | R6_DRIFT | 0.00 /hr | 0 |
| SC-02 (GPS Jamming) | 140.1s-150.1s | YES | 0.50s | R3_GPS_HEALTH | 0.00 /hr | 0 |

- SC-01b held spoof: R6 stays **ACTIVE** from first trigger (146.8s) to the end of the held offset (322.9s) — it no longer resolves mid-spoof.
- Average processing latency: ~10.70 microseconds/frame.
- Smallest reliably detected position jump: 15.0 meters.
- Slow-drift detection floor (held-offset latch): ~1-2 m/s. Sweep (ramp+hold) TTD: 1 m/s → 53s, 2 m/s → 15s, 5.27 m/s → 6.7s, 15 m/s → 3.5s. Normal flight max R6 rate delta 2.67 m/s across all modes incl. tight turns (margin ≥ 1.83 m/s). (Pre-dataset sweep numbers. On the 8 SITL normal flights the worst R6 rate residual is 2.41 m/s with latency correction, margin 2.09 m/s.)

### SITL test-flight dataset (`flight_tests/`, branch `willix_7-flight-dataset`, 16 Dec 2026)

Replay of 11 scripted ArduPlane SITL flights, old `willix_7` detector vs this one. 8 are normal (68.9 min airborne): calm, 10 m/s wind + turbulence, 60° aggressive, full mission with auto-landing, weak GPS (7 sats), 14 sats + crosswind at a 2nd site, gusty mixed, and Saif's V-3 storm (12 m/s, turbulence 4). 3 are attack/fault flights. Delay = first alert after the window starts; false alarm = any alert outside every window (+3 s).

| Flight | Old (d8760c7) | Now |
|---|---|---|
| 8 normal flights | 286 false alarms (R1 200, R2 66, R6 8, R4 7, R7 5) | **0** |
| tf11 storm alone (Saif's V-3 conditions) | 74 (R1 50, R2 12, R4 7, R7 3, R6 2) | **0** |
| tf08 GPS jumps 130 m / 55 m in wind | R1 +0.2 s, +0.4 s; 47 false alarms | R1 +0.2 s, +0.4 s; **0** |
| tf09 drift ramp 30 s to ~155 m | 4 false alarms (R1 also fired +4.4 s, as it did all flight) | R6 +6.2 s; **0** |
| tf10 5→3 sats, then GPS off 15 s | R3 +0.9 s; 6 false alarms | R3 +0.9 s; **0** (the outage is a CSV gap: no-fix rows are dropped by `telemetry_reader`; live, R3 reports it as stale) |
| Team recordings (normal_flight_01, SC-01, SC-01b, SC-02) | 0 false alarms | 0 false alarms; same detections; SC-01b R6 TTD 6.7 s → 5.5 s |

## Live Feed Field Requirements

The detector normalizes field names via `SchemaAdapter`. For the live monitor feed to drive **every** rule, the following channels must be present (canonical name → accepted aliases). When a channel is absent the detector degrades gracefully rather than reading a misleading `0`:

| Rule | Required field(s) | Aliases accepted | If missing |
|---|---|---|---|
| R6 held-offset | `vx`, `vy` (EKF velocity N/E, m/s) | `vx`/`vel_north_mps`/`vn`, `vy`/`vel_east_mps`/`ve` | Held-offset latch **disabled** (rate signal still runs); no false alarm |
| R7 attitude | `roll_deg`, `pitch_deg` (deg) | `roll_deg`/`roll`, `pitch_deg`/`pitch` | R7 inert (reads 0°, never breaches) |
| R1 timing | `raw_gps_time_s` (GPS_RAW_INT.time_usec / 1e6) | `raw_gps_time_s`/`gps_time_s` | Frame arrival time used (relative-to-groundspeed still absorbs sample skips) |
| D-04 dropout | `raw_gps_age_s` (seconds since the last GPS_RAW_INT) | `raw_gps_age_s`/`gps_age_s` | A frozen raw fix can only be recognised by R3 health fields |
| R2 wind vector | `vx`, `vy`, `yaw_deg` | `yaw_deg`/`yaw`/`heading` | Old scalar |airspeed − groundspeed| check (alarms in steady wind) |
| R4 vertical | `baro_alt`, `gps_alt` (m) | `baro_alt`/`baro_alt_m`/`alt_msl`, `raw_alt`/`gps_alt_m`/`gps_alt` | GPS/baro disagreement check disabled; climb-rate (`alt_relative`) still runs |

> **Action for the monitor feed (Seif Osama):** `vx`, `vy`, `roll_deg`, `pitch_deg`, `baro_alt` are in (16 Dec handover). Still wanted: `raw_gps_time_s` and `raw_gps_age_s`. Stamp frames with a monotonic clock: an NTP step in the VM moved time back 1.4 s mid-flight (the detector now survives it, counted in `input_issues['time_backwards']`). `baro_alt` should be the barometer, not EKF `alt_msl` (see limitation 2).

## Known Limitations

0. **Input problems are counted, not hidden:** `AnomalyDetector.input_issues` counts invalid_time, time_backwards, feed_gap, no_raw_position, stale_raw_gps, no_fused_position, gps_health_unknown. Callers should catch `InvalidFrameError` (a `ValueError`) per frame and surface it.

1. **R6 held-offset on long flights:** the GPS-vs-dead-reckoning gap accumulates without re-anchoring, so on very long flights EKF-velocity integration drift could grow the baseline gap. Calibrated clear (29.0 m max on `normal_flight_01`); a periodic re-anchor on multi-sensor-agreement is future work. The held-offset signal also assumes the reported velocity is not itself spoofed (true for the current injector; a spoof that also forges `vx`,`vy` would evade it).
2. **R4 Baro Altitude Proxy:** Current CSV extracts use EKF fused altitude (`alt_msl`) as the barometric altitude proxy; a true independent barometer channel is needed for a genuine GPS-vs-baro cross-check.
3. **Telemetry Heartbeat Filtering:** Autopilot heartbeats are strictly isolated from GCS heartbeats (system 255 / comp 230) to preserve accurate arming state.
