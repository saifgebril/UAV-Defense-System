# ARES Disruptor — Anomaly Detection Module

Telemetry-based cyber-physical anomaly detection engine for **ArduPlane (fixed-wing SITL)** under the **ARES Disruptor** graduation project.

> **Read-Only Contract:** This module strictly observes MAVLink/CSV telemetry and emits structured JSON alerts. It never sends flight commands or modifies autopilot state.

## Execution Pipeline Order (Run from `UAV-Defense-Ubuntu/` root)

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
*(Wait—notice `README.md` had a nested ```` ```bash ```` inside `cat <<'EOF'`! That's completely fine for bash, though keeping each paste short prevents any truncation.)*
Once that finishes cleanly and returns to your normal `yassin@...$` prompt, paste part 2 of `README.md` (`>>` appends cleanly):

```bash
cat <<'EOF' >> ares_anomaly_detector/README.md

## Calibrated Rules (`thresholds/plane.yaml`)

- **Flight Guards:** `10.0 s` cold-start suppression; sensor rules require `is_armed == 1`; aerodynamic rules require `is_armed == 1` and `alt_relative >= 5.0 m`.
- **R1_KINEMATIC (Aerodynamic):** Implied GPS velocity `Δd / Δt`. Warning `> 48.0 m/s` (persistence `2`), Critical `>= 55.0 m/s` (instant tripwire) above nominal 4–5 Hz UDP packet-bunching jitter (observed max `46.1 m/s`).
- **R2_SPEED_DELTA (Aerodynamic):** `|V_airspeed - V_groundspeed| > 8.0 m/s` (persistence `5`).
- **R3_GPS_HEALTH (Sensor):** `fix_type < 3`, `satellites < 6`, or `eph > 3.0 m` (persistence `3`, clearance `5`).
- **R5_GPS_EKF_DIV (Sensor):** Haversine distance between raw GPS and EKF fused position. Warning `> 25.0 m`, Critical `> 35.0 m` (persistence `3`), preserving `8.80 m` margin above the `16.20 m` unstale baseline max.
- **R6_DRIFT (Aerodynamic):** `5.0 s` sliding-window GPS chord displacement speed vs. mean groundspeed (`> 4.5 m/s`, persistence `6`).

## Verified Benchmarks (`normal_flight_01.csv`, 1,267 frames, 316.56 s)

| Scenario | Window | Detected | TTD | In-Attack Rules | Pre-Attack FAR | Post-DeInj |
|---|---|---|---|---|---|---|
| Normal Baseline | None | N/A | N/A | None | **0.00 / hr** | 0 |
| SC-01 (Step Jump) | `140.09s - 155.09s` | YES | `0.00s` | `R1, R5, R6` | **0.00 / hr** | 2 |
| SC-01b (Slow Drift) | `140.09s - 325.12s` | YES | `10.74s` | `R6_DRIFT` | **0.00 / hr** | 0 |
| SC-02 (GPS Jamming) | `140.09s - 150.09s` | YES | `0.50s` | `R3_GPS_HEALTH` | **0.00 / hr** | 0 |

### Known Sensitivity Limits
- **Step Jumps (`sweep_jumps.py`):** `<= 10 m` undetected; `15 m` detected in `2.00 s`; `>= 20 m` detected in `0.00 s`.
- **Slow Drift (`sweep_drift.py`):** `>= 4.50 m/s` detected in `8.74 s - 13.24 s`; `0` alerts across `465` tight-turn frames (`max R6 = 2.58 m/s`). Scalar chord-speed R6 can miss constant-direction `~5.5 m/s` drifts orthogonal to heading during continuous `CIRCLE` turns.
