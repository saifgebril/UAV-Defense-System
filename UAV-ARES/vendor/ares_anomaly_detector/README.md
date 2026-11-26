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
- **R6_DRIFT:** 5.0s windowed displacement speed vs mean groundspeed (> 4.5 m/s Warn / > 7.0 m/s Crit, persist 6).
- **R7_ATTITUDE:** |roll| > 65.0 deg Warn / 75.0 deg Crit; |pitch| > 45.0 deg Warn / 60.0 deg Crit (persist 2, clear 5).

## Verified Benchmark Performance (`normal_flight_01.csv`, 1,267 frames, 316.56s)

| Scenario | Window | Detected | TTD | In-Attack Rules | Pre-Attack FAR | Post-DeInj |
|---|---|---|---|---|---|---|
| Normal Flight | Full flight | N/A | N/A | None | 0.00 /hr | 0 |
| SC-01 (Step Jump) | 140.1s-155.1s | YES | 0.00s | R1, R5, R6 | 0.00 /hr | 2 |
| SC-01b (Slow Drift) | 140.1s-325.1s | YES | 10.74s | R6_DRIFT | 0.00 /hr | 0 |
| SC-02 (GPS Jamming) | 140.1s-150.1s | YES | 0.50s | R3_GPS_HEALTH | 0.00 /hr | 0 |

- Average processing latency: ~10.70 microseconds/frame.
- Smallest reliably detected position jump: 15.0 meters.
- Slow drift detection floor: 4.50 m/s.

## Known Limitations

1. **R6 Geometric Sensitivity in Circling:** Constant-direction slow drift during continuous CIRCLE turns can be geometrically attenuated across certain circle phases due to scalar chord-speed comparison vs vector velocity.
2. **R4 Baro Altitude Proxy:** Current CSV extracts use EKF fused altitude (`alt_msl`) as the barometric altitude proxy.
3. **Telemetry Heartbeat Filtering:** Autopilot heartbeats are strictly isolated from GCS heartbeats (system 255 / comp 230) to preserve accurate arming state.
