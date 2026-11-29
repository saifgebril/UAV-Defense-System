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

- **Flight Guards:** 10.0s cold-start suppression; sensor rules require `is_armed == 1`; aerodynamic rules require `is_armed == 1` and `alt_relative >= 5.0m`.
- **R1_KINEMATIC:** Implied GPS velocity Δd/Δt. Warn > 48.0 m/s (persist 2), Crit >= 55.0 m/s (instant tripwire) above UDP packet-jitter nominal peak (46.1 m/s).
- **R2_SPEED_DELTA:** |V_air - V_ground| > 8.0 m/s Warn / > 14.0 m/s Crit (persist 5).
- **R3_GPS_HEALTH:** fix < 3, sats < 6, or eph > 3.0m (persist 3, clear 5). Sentinel guarded (sats != 255, eph < 655.0).
- **R4_VERTICAL:** |d(alt_rel)/dt| > 12.0 m/s Warn; |gps_alt - baro_alt| > 25.0 m Crit (persist 2, clear 5).
- **R5_GPS_EKF_DIV:** Haversine raw GPS vs EKF fused. Warn > 25.0m, Crit > 35.0m (persist 3).
- **R6_DRIFT:** two signals under one rule. (a) *Rate:* 5.0s windowed GPS displacement speed vs mean groundspeed (> 4.5 m/s Warn / > 7.0 m/s Crit, persist 6) catches the drift ramp. (b) *Held-offset latch:* cumulative GPS displacement minus the integral of the EKF velocity (`vx`,`vy`) — this gap equals the standing spoof offset (> 50.0 m Warn / > 90.0 m Crit), so a **held** offset stays detected until it is removed (vector form → turning does not matter). Resolves only when the rate is normal **and** the gap falls below 25.0 m.
- **R7_ATTITUDE:** |roll| > 65.0 deg Warn / 75.0 deg Crit; |pitch| > 45.0 deg Warn / 60.0 deg Crit (persist 2, clear 5).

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
- Slow-drift detection floor (held-offset latch): ~1-2 m/s. Sweep (ramp+hold) TTD: 1 m/s → 53s, 2 m/s → 15s, 5.27 m/s → 6.7s, 15 m/s → 3.5s. Normal flight max R6 rate delta 2.67 m/s across all modes incl. tight turns (margin ≥ 1.83 m/s).

## Live Feed Field Requirements

The detector normalizes field names via `SchemaAdapter`. For the live monitor feed to drive **every** rule, the following channels must be present (canonical name → accepted aliases). When a channel is absent the detector degrades gracefully rather than reading a misleading `0`:

| Rule | Required field(s) | Aliases accepted | If missing |
|---|---|---|---|
| R6 held-offset | `vx`, `vy` (EKF velocity N/E, m/s) | `vx`/`vel_north_mps`/`vn`, `vy`/`vel_east_mps`/`ve` | Held-offset latch **disabled** (rate signal still runs); no false alarm |
| R7 attitude | `roll_deg`, `pitch_deg` (deg) | `roll_deg`/`roll`, `pitch_deg`/`pitch` | R7 inert (reads 0°, never breaches) |
| R4 vertical | `baro_alt`, `gps_alt` (m) | `baro_alt`/`baro_alt_m`/`alt_msl`, `raw_alt`/`gps_alt_m`/`gps_alt` | GPS/baro disagreement check disabled; climb-rate (`alt_relative`) still runs |

> **Action for the monitor feed (Seif Osama):** add `vx`, `vy`, `roll_deg`, `pitch_deg`, and a true barometric `baro_alt` to the live telemetry record so R4/R6/R7 are fully live. `baro_alt` should be the barometer, not EKF `alt_msl` (see limitation 2).

## Known Limitations

1. **R6 held-offset on long flights:** the GPS-vs-dead-reckoning gap accumulates without re-anchoring, so on very long flights EKF-velocity integration drift could grow the baseline gap. Calibrated clear (29.0 m max on `normal_flight_01`); a periodic re-anchor on multi-sensor-agreement is future work. The held-offset signal also assumes the reported velocity is not itself spoofed (true for the current injector; a spoof that also forges `vx`,`vy` would evade it).
2. **R4 Baro Altitude Proxy:** Current CSV extracts use EKF fused altitude (`alt_msl`) as the barometric altitude proxy; a true independent barometer channel is needed for a genuine GPS-vs-baro cross-check.
3. **Telemetry Heartbeat Filtering:** Autopilot heartbeats are strictly isolated from GCS heartbeats (system 255 / comp 230) to preserve accurate arming state.
