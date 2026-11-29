"""Train the Isolation Forest on NORMAL flights.

  PYTHONPATH=src python -m ares_ml.train                       # uses the vendored normal flight
  PYTHONPATH=src python -m ares_ml.train --normal a.csv b.csv  # add every new normal flight here
Training takes about a second, so the model is not stored in git: retrain on your machine.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import List

import numpy as np

from .features import FeatureExtractor
from .model import METHODS, save_model, train_model


def read_csv(path) -> List[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def feature_stream(rows: List[dict]):
    """Per-frame features for one flight, in order. Yields dicts with t, airborne, x."""
    fx = FeatureExtractor()
    for r in rows:
        f = fx.update(r)
        if f is not None:
            yield f


def airborne_matrix(rows: List[dict], exclude=None) -> np.ndarray:
    """Training matrix of airborne frames. exclude=(t0, t1) drops frames in that time range."""
    X = []
    for f in feature_stream(rows):
        if not f["airborne"]:
            continue
        if exclude and exclude[0] <= f["t"] <= exclude[1]:
            continue
        X.append(f["x"])
    return np.asarray(X, dtype=float)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    root = Path(__file__).resolve().parents[2]
    default_csv = root / "vendor" / "ares_anomaly_detector" / "data" / "processed" / "normal_flight_01.csv"
    ap.add_argument("--normal", nargs="+", default=[str(default_csv)], help="normal-flight CSV file(s)")
    ap.add_argument("--method", choices=METHODS, default="knn")
    ap.add_argument("--out", default=str(root / "models" / "ares_ml.joblib"))
    ap.add_argument("--quantile", type=float, default=0.995, help="warn threshold = this quantile of training scores")
    a = ap.parse_args(argv)
    X = np.vstack([airborne_matrix(read_csv(p)) for p in a.normal])
    if len(X) < 200:
        print(f"Only {len(X)} airborne frames: too few to train a useful model. Record more normal flights.")
        return 2
    bundle = train_model(X, method=a.method, warn_quantile=a.quantile)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    save_model(bundle, a.out)
    print(f"[{a.method}] trained on {len(X)} airborne frames from {len(a.normal)} flight(s); warn={bundle['warn']:.3f} crit={bundle['crit']:.3f}")
    print(f"saved {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
