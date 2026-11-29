"""Rules vs ML vs both, event level. Same scenarios and metrics as the rule harness.

  PYTHONPATH=src python -m ares_ml.evaluate [--data DIR] [--detector-src DIR]
The ML model for each scenario is trained WITHOUT the attack window (and a margin), so it has not seen
the normal counterpart of the attacked frames. A blocked cross-validation on the normal flight
estimates false alarms on unseen parts of a flight. All of this uses ONE normal flight: see README.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .model import METHODS, MLDetector, score_matrix, train_model
from .train import airborne_matrix, feature_stream, read_csv

SCENARIOS = [("SC-01 step jump", "attack_flight_sc01.csv"),
             ("SC-01b slow drift", "attack_flight_sc01b_drift.csv"),
             ("SC-02 GPS degradation", "attack_flight_sc02_health.csv")]


def default_paths():
    here = Path(__file__).resolve()
    root = here.parents[2]                       # .../UAV-ARES
    det = root / "vendor" / "ares_anomaly_detector"
    return det / "data" / "processed", det / "src"


def window(rows) -> Optional[tuple]:
    ts = [float(r["relative_time_sec"]) for r in rows if str(r.get("is_attack", "0")) in ("1", "True", "true")]
    return (min(ts), max(ts)) if ts else None


def summarize(triggers: List[float], win, flight_s: float, grace: float = 3.0) -> Dict:
    a, b = win
    inside = [t for t in triggers if a <= t <= b]
    pre = [t for t in triggers if t < a]
    post = [t for t in triggers if t > b + grace]
    return {"detected": bool(inside), "ttd": (min(inside) - a) if inside else None,
            "pre_false": len(pre), "post": len(post)}


def run_ml(bundle, rows) -> List[float]:
    det = MLDetector(bundle)
    return [al["flight_time_s"] for r in rows for al in det.process_frame(r) if al["state"] == "TRIGGERED"]


def run_rules(det_src: Path, rows):
    sys.path.insert(0, str(det_src))
    from detection import AnomalyDetector          # vendored rule detector (Yassin)
    d = AnomalyDetector()
    trig, fired = [], set()
    for r in rows:
        for al in d.process_frame(r):
            if al.state == "TRIGGERED":
                trig.append(al.flight_time_s)
                fired.add(al.rule_id)
    return trig, sorted(fired)


def count_events(scores, thr, persistence=3, clearance=5) -> int:
    bad = good = ev = 0
    open_ = False
    for s in scores:
        if s >= thr:
            bad, good = bad + 1, 0
            if not open_ and bad >= persistence:
                open_, ev = True, ev + 1
        else:
            good, bad = good + 1, 0
            if open_ and good >= clearance:
                open_ = False
    return ev


def blocked_cv(normal_rows, method: str, k: int = 5):
    """Train on k-1 contiguous blocks of the airborne normal flight, score the held-out block."""
    fr = [f for f in feature_stream(normal_rows) if f["airborne"]]
    X = np.asarray([f["x"] for f in fr], dtype=float)
    idx = np.array_split(np.arange(len(X)), k)
    events, secs, maxs = 0, 0.0, []
    for i in range(k):
        tr = np.concatenate([idx[j] for j in range(k) if j != i])
        b = train_model(X[tr], method=method)
        s = score_matrix(b, X[idx[i]])
        events += count_events(s, b["warn"])
        secs += fr[idx[i][-1]]["t"] - fr[idx[i][0]]["t"]
        maxs.append(float(s.max() / b["warn"]))
    return events, secs, maxs


def main(argv=None) -> int:
    dd, ds = default_paths()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(dd))
    ap.add_argument("--detector-src", default=str(ds))
    ap.add_argument("--normal", default="normal_flight_01.csv")
    a = ap.parse_args(argv)
    data = Path(a.data)
    normal = read_csv(data / a.normal)

    print("=" * 78 + "\nRULES vs ML  (event level; one normal flight, synthetic injections)\n" + "=" * 78)
    print(f"{'Scenario':24}{'Method':12}{'Detected':10}{'TTD':9}{'Pre-attack false':18}{'After attack':12}")
    for name, fn in SCENARIOS:
        rows = read_csv(data / fn)
        win = window(rows)
        flight_s = float(rows[-1]["relative_time_sec"]) - float(rows[0]["relative_time_sec"])
        margin_end = win[0] + min(win[1] - win[0], 60.0)
        X = airborne_matrix(normal, exclude=(win[0] - 5.0, margin_end + 10.0))
        rt, fired = run_rules(Path(a.detector_src), rows)
        res = [("Rules", summarize(rt, win, flight_s))]
        res += [(f"ML-{m}", summarize(run_ml(train_model(X, method=m), rows), win, flight_s)) for m in METHODS]
        for lab, r in res:
            ttd = f"{r['ttd']:.2f}s" if r["ttd"] is not None else "-"
            print(f"{name:24}{lab:12}{'YES' if r['detected'] else 'NO':10}{ttd:9}{r['pre_false']:<18}{r['post']:<12}")
        print(f"{'':24}{'(rules fired: ' + ', '.join(fired) + ')':s}")
    print("-" * 78)
    print("ML false alarms on UNSEEN parts of the normal flight (5-fold blocked CV):")
    for m in METHODS:
        ev, secs, maxs = blocked_cv(normal, m)
        print(f"  {m:8} {ev} alert(s) in {secs:.0f} s; worst score / limit per block: {', '.join(f'{v:.2f}' for v in maxs)}")
    print("  NOTE: ~3.5 minutes of one flight cannot prove a low false-alarm rate. More normal flights are needed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
