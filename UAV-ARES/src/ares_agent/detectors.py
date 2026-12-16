"""Loads the rule detector (vendored, Yassin) and the ML detector, and gives both one interface."""
from __future__ import annotations

import hashlib
import sys
from typing import Any, Dict, List, Tuple

from .config import AgentConfig

Alert = Tuple[str, str, str]          # (source, rule_id, state)
MAX_CONSECUTIVE_ERRORS = 3


def _norm(a: Any) -> Tuple[str, str]:
    if isinstance(a, dict):
        return str(a.get("rule_id")), str(a.get("state"))
    return str(getattr(a, "rule_id")), str(getattr(a, "state"))


def _ml_from_file(cfg: AgentConfig):
    """Load the shared, pre-trained model. Checks it matches the feature list this code computes."""
    import hashlib                                          # noqa: PLC0415
    from ares_ml.features import FEATURES                   # noqa: PLC0415
    from ares_ml.model import MLDetector, load_model        # noqa: PLC0415
    path = cfg.path(cfg.ml.model_file)
    if not path.is_file():
        raise FileNotFoundError(f"ml.model_file not found: {path} (train it once with "
                                "`PYTHONPATH=src python -m ares_ml.train` and copy the same file to both machines)")
    bundle = load_model(str(path))
    if not isinstance(bundle, dict) or "model" not in bundle or "scaler" not in bundle:
        raise ValueError(f"{path} is not an ares_ml model bundle")
    if list(bundle.get("features", [])) != list(FEATURES):
        raise ValueError(f"{path} was trained on features {bundle.get('features')}, this code computes {list(FEATURES)}")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    note = (f"ML loaded from {cfg.ml.model_file} (method {bundle.get('method')}, {bundle.get('n_train')} frames, "
            f"sha256 {sha})")
    if bundle.get("method") != cfg.ml.method:
        note += f"; ml.method {cfg.ml.method} ignored, the file's method is used"
    return MLDetector(bundle), note


class Detectors:
    def __init__(self, rules=None, ml=None, notes=None, ml_model=None) -> None:
        self.rules, self.ml, self.notes = rules, ml, list(notes or [])
        self.ml_model = ml_model
        self.errors = 0
        self.consecutive_errors = {"ares_detector": 0, "ares_ml": 0}

    @property
    def healthy(self) -> bool:
        loaded = {"ares_detector": self.rules, "ares_ml": self.ml}
        return any(d is not None and self.consecutive_errors[k] < MAX_CONSECUTIVE_ERRORS for k, d in loaded.items())

    @classmethod
    def load(cls, cfg: AgentConfig) -> "Detectors":
        rules, ml, notes, ml_model = None, None, [], None
        try:
            src = str(cfg.path(cfg.detector_src))
            if src not in sys.path:
                sys.path.insert(0, src)
            from detection import AnomalyDetector            # noqa: PLC0415
            rules = AnomalyDetector("plane")
        except Exception as exc:
            notes.append(f"rule detector NOT loaded: {type(exc).__name__}: {exc}")
        if cfg.ml.enabled:
            try:
                if cfg.ml.model_file:
                    ml, note = _ml_from_file(cfg)
                    notes.append(note)
                    ml_model = {"source": "file", "n_train": ml.b.get("n_train"),
                                "sha256": hashlib.sha256(cfg.path(cfg.ml.model_file).read_bytes()).hexdigest()[:12]}
                else:
                    from ares_ml.model import detector_from_csv   # noqa: PLC0415
                    ml = detector_from_csv(*[str(cfg.path(p)) for p in cfg.ml.normal_csvs], method=cfg.ml.method)
                    ml_model = {"source": "csv", "n_train": ml.b.get("n_train"), "sha256": None}
                    notes.append(f"ML trained at start-up from {len(cfg.ml.normal_csvs)} CSV(s) "
                                 "(no ml.model_file set: ground and onboard models may differ)")
            except Exception as exc:
                notes.append(f"ML detector NOT loaded: {type(exc).__name__}: {exc}")
        if rules is None and ml is None:
            raise RuntimeError("no detector could be loaded, the agent cannot judge GPS trust. " + "; ".join(notes))
        return cls(rules, ml, notes, ml_model)

    def process(self, record: Dict[str, Any]) -> List[Alert]:
        out: List[Alert] = []
        for source, det in (("ares_detector", self.rules), ("ares_ml", self.ml)):
            if det is None:
                continue
            try:
                alerts = [(source, *_norm(a)) for a in det.process_frame(dict(record))]
                self.consecutive_errors[source] = 0
                out.extend(alerts)
            except Exception:                                  # one bad record must not stop the agent
                self.errors += 1
                self.consecutive_errors[source] += 1
        return out

    def status(self) -> Dict[str, Any]:
        return {"rules_loaded": self.rules is not None, "ml_loaded": self.ml is not None, "errors": self.errors, "detection_healthy": self.healthy, "ml_model": self.ml_model,
                "notes": self.notes}
