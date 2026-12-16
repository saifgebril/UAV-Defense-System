# Truth files for the synthetic scenarios

Truth files for the four CSVs in `vendor/ares_anomaly_detector/data/processed/` (one normal flight and
three injections made from it), so `tools/score_results.py` can run on them before real recordings exist.
Attack windows are the rows with `is_attack = 1` in each CSV (same windows as `src/ares_ml/evaluate.py`).

Two optional fields that real recordings do not need:
- `csv`: where the recording is, relative to this file (the CSVs stay in `vendor/`, unchanged).
- `derived_from`: the normal flight an injection was made from. That flight is never used to train the ML
  for the injection; if it is the only normal flight, the scorer falls back to it with the attack window
  removed (as `evaluate.py` does) and marks the result with `*`.
