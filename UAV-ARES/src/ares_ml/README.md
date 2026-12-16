# ares_ml: ML anomaly detector (runs next to rules R1-R7)

Unsupervised novelty detection. It learns what **normal** flight telemetry looks like and flags
records that are far from it. No attack labels are needed for training. **Read-only:** it only
reads telemetry records and returns alert dicts; it never sends anything to the aircraft.

## Run it (from `UAV-ARES/`)

```bash
pip install -r requirements-ml.txt
PYTHONPATH=src python -m ares_ml.evaluate      # rules vs ML table on SC-01, SC-01b, SC-02
PYTHONPATH=src python -m ares_ml.train         # train on the vendored normal flight -> models/ares_ml.joblib
PYTHONPATH=src python -m ares_ml.train --normal flight1.csv flight2.csv ...   # add new normal flights
PYTHONPATH=src python -m pytest tests/ares_ml  # 9 tests
```

In code: `MLDetector(bundle).process_frame(row)` has the same call pattern as the rule detector and
returns alerts with the same lifecycle (TRIGGERED, ACTIVE every 3 s, RESOLVED), `rule_id = "ML_ANOMALY"`,
`source = "ares_ml"`. `detector_from_csv("normal.csv")` trains in memory and returns a detector.
Input rows use the detector CSV / telemetry-feed field names (`raw_lat`, `lat`, `groundspeed_fused`, ...).

## How it works

1. **Features** (`features.py`): 8 *consistency* values per record, not raw positions:
   GPS-vs-EKF distance, implied GPS speed vs groundspeed, 5 s GPS displacement speed vs the mean
   groundspeed in that window, airspeed vs groundspeed, GPS vs EKF altitude, EPH, satellites, fix type.
   Roll and pitch are not used yet because the live feed does not carry them.
2. **Scaling**: robust, learned from normal data, with a minimum spread per feature so a value that never
   changed in training (satellites, fix type) can still be judged.
3. **Model** (`model.py`): default **kNN distance** (mean distance to the 10 nearest normal frames).
   LOF and Isolation Forest are kept for comparison. Warn threshold = 99.5 % quantile of the training
   scores; critical = 2 x warn. An alert opens after 3 frames above the limit, closes after 5 below.

Only airborne frames are scored (armed, >= 5 m, after a 10 s cold start), the same guards as the rules.

## Results (2026-11-29, one normal flight, synthetic injections)

For each scenario the model is trained **without** the attack window plus a margin.

| Scenario | Rules | ML kNN | ML LOF | ML Isolation Forest |
|---|---|---|---|---|
| SC-01 step jump | 0.00 s | 0.50 s | 0.50 s | not detected |
| SC-01b slow drift | 10.74 s | **7.74 s** | 8.00 s | not detected |
| SC-02 GPS degradation | 0.50 s | 0.50 s | 0.50 s | not detected |
| False alerts before the attack | 0 | 0 | 0 | 0 |

Normal flight, model trained on the whole flight: **0 alerts** (in-sample).
Unseen parts of the normal flight (5-fold blocked cross-validation, 212 s): **1 alert** for each method.
It is in the take-off/climb block (111-115 s): GPS/EKF gap up to 16 m and altitude gap up to 5.5 m
happen only at take-off, and with one flight the held-out block has no other take-off to learn from.

### What we learned

- **Isolation Forest does not work here.** It splits only inside the training range, so a 135 m
  GPS/EKF gap (training max 16 m) scores no higher than the most extreme normal frame: the score
  saturates. It also cannot split a feature that is constant in training, so it is blind to a satellite
  drop. A distance-based model (kNN, LOF) grows with distance and fixes both.
- **A held spoofing offset is invisible to every per-frame consistency check.** In SC-01b the ML alert
  covers 7.4 % of the attack and rule R6 5.0 %: once the offset stops growing and the EKF follows the
  spoofed GPS, all position sources agree again. Detecting it needs an outside reference, e.g. the
  course monitor's cross-track alert (M1) or dead reckoning from airspeed and heading.
- **Bug found and fixed:** comparing window GPS speed with the *current* groundspeed made every
  acceleration (take-off) look like drift. It now uses the mean groundspeed over the same window.

### Limits (say these in the report)

One normal flight (854 airborne frames), synthetic injections, one aircraft type, one take-off.
212 s of held-out flight cannot show a low false-alarm rate. **Record 5-10 normal flights** (different
wind, speed, missions), retrain with all of them and re-run `ares_ml.evaluate`.

## Not done yet

- ~~Feed the ML alerts into the backend pipeline~~ Done 2026-11-29: `ares_backend.adapters.MLAdapter`, `ml:` section in
  `configs/backend.yaml`, `--no-ml`, status under `/api/status` -> `ml`, incidents `ML_ANOMALY` with `detection_source`
  and per-feature deviation in the evidence logs. Tests: `tests/ares_backend/test_ml_integration.py`.
  Caveat: the `results/demo_real` attack feeds are the training flight with injections, so the demo is in-sample.
- Roll/pitch features once the telemetry feed carries ATTITUDE.
- Use it inside the onboard agent (VM1) as one of the "GPS under attack" signals.
