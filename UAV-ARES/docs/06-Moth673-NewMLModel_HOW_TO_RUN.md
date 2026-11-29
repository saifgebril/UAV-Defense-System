# 06-Moth673-NewMLModel: how to run the ML anomaly detector with the ground system

Branch: `06-Moth673-NewMLModel` (author: Moth673 / Tamer). Based on `unified-ares-integration` (`9233195`).

## What this branch adds

- `src/ares_ml/`: an ML anomaly detector (kNN novelty model; LOF and Isolation Forest kept for comparison).
  It learns what normal flight telemetry looks like and raises `ML_ANOMALY` alerts when a record is far from it.
  It runs **next to** rules R1-R7; it does not replace them.
- The backend runs the rules and the ML model on every telemetry record (`src/ares_backend/adapters.py` `MLAdapter`,
  `pipeline.py`, `ml:` section in `configs/backend.yaml`, `--no-ml` flag).
- Dashboard: every incident shows **Detected by** (Rule detector (R1-R7) / ML model / Course monitor (M1-M4)).
  For ML incidents the **Logs** tab lists the 8 features, most abnormal first.
- `/api/status` has an `ml` section: loaded or not, why not, what it was trained on, its limits.
- Tests: `tests/ares_ml/` (9) and `tests/ares_backend/test_ml_integration.py` (16).

Read-only like the rest of the ground system: nothing here sends a command to the aircraft.

## Step by step

All commands run from the `UAV-ARES/` folder. Linux/macOS shown; on Windows use `python` and `\` paths and
`set PYTHONPATH=src` instead of `PYTHONPATH=src ...`.

### 1. Get the branch

```bash
git fetch origin
git checkout 06-Moth673-NewMLModel
cd UAV-ARES
```

### 2. Install (Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-ml.txt
```

`requirements-ml.txt` = numpy, scikit-learn, joblib. **Offline VM:** download these wheels on a machine with
internet (`pip download -r requirements-ml.txt -d wheels`) and install with `pip install --no-index --find-links wheels -r requirements-ml.txt`.

### 3. Run the tests

```bash
python run_tests.py
```

Expected: every suite PASS, including `ML anomaly detector (src/ares_ml)`.
Known, harmless: `Vendored code unchanged (SHA-256)` may FAIL on 4 CSV files. That is a line-ending difference
(CRLF in Yassin's branch, LF in the vendored copy), not a code change.

### 4. See rules vs ML on the recordings (optional)

```bash
PYTHONPATH=src python -m ares_ml.evaluate
```

Expected (2026-11-29): SC-01 rules 0.00 s / kNN 0.50 s; SC-01b slow drift rules 10.74 s / **kNN 7.74 s**;
SC-02 both 0.50 s; Isolation Forest detects nothing; 0 false alerts before the attacks.

### 5. Start the ground system on a replay

```bash
python main.py --feed-dir results/demo_real/sc01b_slow_drift/logs
```

On start-up it reads `configs/backend.yaml`, loads Yassin's detector and Belal's mission impact from `vendor/`,
**trains the kNN model on `vendor/ares_anomaly_detector/data/processed/normal_flight_01.csv` (about 1 second)**,
then serves the API and the dashboard on port 8000.

Other recordings: `results/demo_real/normal/logs` (expect no incidents), `sc01_step_jump/logs`, `sc02_gps_degradation/logs`.

### 6. Check that everything loaded

Open `http://127.0.0.1:8000/api/status`. All three must be `true`:

- `detector.loaded`
- `ml.loaded` (also shows `trained.frames` about 854, `warn` about 0.63)
- `mission_impact.loaded`

If `ml.loaded` is false, `ml.error` says why (usually scikit-learn not installed). The rest keeps working.
The console banner only shows what is *configured*; `/api/status` shows what actually *loaded*.

### 7. Open the dashboard

`http://127.0.0.1:8000/ui/?mode=live`

On the slow-drift replay you should see an `ML_ANOMALY` incident (Detected by: ML model) that starts about 3 s
**before** the `R6_DRIFT` incident (Detected by: Rule detector). Open it; the Logs tab shows `chord_minus_gs` as
the most abnormal feature.

### 8. Live simulator (two VMs)

Same as `docs/TOMORROW_RUNBOOK.md`; the ML model starts automatically with the backend. Start without
`--feed-dir` (default `results/vm/logs`). Use `python main.py --no-ml` to compare without the model.

## Settings (`configs/backend.yaml`)

```yaml
ml:
  enabled: true
  method: knn                  # knn | lof | iforest
  normal_csvs:                 # add every new NORMAL flight here, then restart
    - "../vendor/ares_anomaly_detector/data/processed/normal_flight_01.csv"
  # model_file: "../models/ares_ml.joblib"    # or a model made by: PYTHONPATH=src python -m ares_ml.train
```

## Limits (say these at the evaluation)

- Trained on **one** normal flight (about 3.5 minutes airborne). The `demo_real` attack recordings are that same
  flight with software-injected attacks, so the demo is **in-sample**: it shows the integration works, not the
  false-alarm rate. More normal flights (Seif Emad) are needed; add them to `normal_csvs`.
- A held spoofing offset (drift that stops growing) is invisible to every per-frame check, rules and ML alike.
- Roll/pitch are not used yet (the live feed does not carry them).
- Not yet tested in a browser on the defensive VM or on a live SITL flight.
