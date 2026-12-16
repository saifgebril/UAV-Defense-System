"""Novelty models (kNN distance, LOF, Isolation Forest) + a streaming detector that emits alerts like the rule detector does."""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor, NearestNeighbors

from .features import FEATURES, FeatureExtractor

RULE_ID = "ML_ANOMALY"
METHODS = ("knn", "lof", "iforest")

# Smallest spread we accept per feature (same order as FEATURES). Without a floor, a feature that never
# changed in training (satellites, fix type) gets scale 0 and the model cannot judge a change in it.
SCALE_FLOOR = np.array([5.0, 5.0, 2.0, 1.0, 2.0, 0.5, 1.0, 1.0])


class _Scaler:
    """Robust scaling learned from normal data: (x - median) / max(p99 - p1, floor)."""

    def __init__(self, X: np.ndarray):
        self.c = np.median(X, axis=0)
        self.s = np.maximum(np.quantile(X, 0.99, axis=0) - np.quantile(X, 0.01, axis=0), SCALE_FLOOR)

    def __call__(self, X: np.ndarray) -> np.ndarray:
        return (np.asarray(X, dtype=float) - self.c) / self.s


class _KNN:
    """Mean distance to the k nearest normal frames. Grows with distance, so it does not saturate."""

    def __init__(self, k: int = 10):
        self.k = k

    def fit(self, Z):
        self.nn = NearestNeighbors(n_neighbors=self.k + 1).fit(Z)
        d, _ = self.nn.kneighbors(Z)
        self.train_scores = d[:, 1:].mean(axis=1)          # leave-self-out
        return self

    def score(self, Z):
        d, _ = self.nn.kneighbors(Z, n_neighbors=self.k)
        return d.mean(axis=1)


class _LOF:
    def __init__(self, k: int = 20):
        self.m = LocalOutlierFactor(n_neighbors=k, novelty=True)

    def fit(self, Z):
        self.m.fit(Z)
        self.train_scores = -self.m.negative_outlier_factor_
        return self

    def score(self, Z):
        return -self.m.score_samples(Z)


class _IForest:
    def __init__(self, seed: int = 42):
        self.m = IsolationForest(n_estimators=200, random_state=seed, n_jobs=1)

    def fit(self, Z):
        self.m.fit(Z)
        self.train_scores = -self.m.score_samples(Z)
        return self

    def score(self, Z):
        return -self.m.score_samples(Z)


def train_model(X: np.ndarray, method: str = "knn", warn_quantile: float = 0.995, crit_factor: float = 2.0) -> Dict[str, Any]:
    """Fit on NORMAL airborne frames only. Returns a bundle (scaler + model + thresholds + feature list).

    warn = the `warn_quantile` of the training scores; crit = crit_factor x warn (knn/lof) or warn + 0.05 (iforest).
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    X = np.asarray(X, dtype=float)
    scaler = _Scaler(X)
    m = {"knn": _KNN, "lof": _LOF, "iforest": _IForest}[method]().fit(scaler(X))
    warn = float(np.quantile(m.train_scores, warn_quantile))
    if not np.isfinite(warn) or warn <= 0:
        raise ValueError(f"degenerate training data: warn threshold is {warn}, need a finite value above 0")
    crit = warn + 0.05 if method == "iforest" else warn * crit_factor
    return {"method": method, "scaler": scaler, "model": m, "features": list(FEATURES), "warn": warn,
            "crit": float(crit), "n_train": int(len(X)), "warn_quantile": warn_quantile}


def score_matrix(bundle: Dict[str, Any], X) -> np.ndarray:
    return bundle["model"].score(bundle["scaler"](X))


def save_model(bundle: Dict[str, Any], path: str) -> None:
    import joblib
    joblib.dump(bundle, path)


def load_model(path: str) -> Dict[str, Any]:
    """Only load model files this project created: joblib files are pickles and can run code."""
    import joblib
    return joblib.load(path)


def detector_from_csv(*normal_csvs: str, method: str = "knn") -> "MLDetector":
    """Convenience for the backend/agent: train in memory from normal-flight CSVs and return a detector."""
    from .train import airborne_matrix, read_csv
    X = np.vstack([airborne_matrix(read_csv(p)) for p in normal_csvs])
    return MLDetector(train_model(X, method=method))


class MLDetector:
    """Same call pattern as the rule detector: process_frame(row) -> list of alert dicts.

    Opens an alert after `persistence` consecutive frames above the warn threshold,
    repeats it as ACTIVE every `heartbeat_s`, resolves after `clearance` normal frames.
    """

    def __init__(self, bundle: Dict[str, Any], persistence: int = 3, clearance: int = 5, heartbeat_s: float = 3.0):
        self.b, self.persistence, self.clearance, self.heartbeat_s = bundle, persistence, clearance, heartbeat_s
        self.fx = FeatureExtractor()
        self._bad = self._good = 0
        self._open: Optional[str] = None
        self._last_beat = 0.0

    def score(self, x: List[float]) -> float:
        return float(score_matrix(self.b, [x])[0])

    def process_frame(self, row: Dict[str, Any]) -> List[Dict[str, Any]]:
        f = self.fx.update(row)
        if f is None:
            return []
        out: List[Dict[str, Any]] = []
        if not f["airborne"]:
            if self._open:
                out.append(self._alert("RESOLVED", self.score(f["x"]), f["t"], row, f, "The aircraft is no longer airborne, so the ML alert is closed."))
            self._open, self._bad, self._good = None, 0, 0
            return out
        s, t = self.score(f["x"]), f["t"]
        if s >= self.b["warn"]:
            self._bad, self._good = self._bad + 1, 0
            if self._open is None and self._bad >= self.persistence:
                self._open, self._last_beat = f"ML-{uuid.uuid4().hex[:8].upper()}", t
                out.append(self._alert("TRIGGERED", s, t, row, f))
            elif self._open and t - self._last_beat >= self.heartbeat_s:
                self._last_beat = t
                out.append(self._alert("ACTIVE", s, t, row, f))
        else:
            self._good, self._bad = self._good + 1, 0
            if self._open and self._good >= self.clearance:
                out.append(self._alert("RESOLVED", s, t, row, f))
                self._open = None
        return out

    def _alert(self, state: str, s: float, t: float, row: Dict[str, Any], f: Dict[str, Any],
               description: Optional[str] = None) -> Dict[str, Any]:
        crit = s >= self.b["crit"]
        # How far each feature is from normal, in units of its normal spread (what drove the score).
        z = self.b["scaler"]([f["x"]])[0]
        return {
            "alert_id": self._open, "timestamp": time.time(), "flight_time_s": t, "state": state,
            "rule_id": RULE_ID, "rule_name": f"ML_{self.b['method'].upper()}_Anomaly_Score",
            "severity": "CRITICAL" if crit else "WARNING", "confidence": round(min(0.99, 0.5 + 0.25 * s / self.b["warn"]), 2),
            "description": description or f"Telemetry pattern is unlike normal flight (anomaly score {s:.3f}, limit {self.b['warn']:.3f}). "
                           f"Consistent with sensor spoofing or a fault.",
            "telemetry_context": {k: row.get(k) for k in ("flight_mode", "is_armed", "lat", "lon")},
            "metrics": {"observed_value": round(s, 4), "baseline_threshold": round(self.b["warn"], 4),
                        "unit": "score", "features": dict(zip(FEATURES, [round(v, 3) for v in f["x"]])),
                        "feature_deviation": dict(zip(FEATURES, [round(float(v), 2) for v in z]))},
            "mitigation_hint": "ML anomaly: compare with rule alerts; verify GPS against other sources.",
            "source": "ares_ml",
        }
