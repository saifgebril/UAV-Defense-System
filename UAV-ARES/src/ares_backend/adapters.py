"""Adapters that load the other team members' code without copying it.

* ``DetectorAdapter``  - ``ares_anomaly_detector/src/detection.py`` (Yassin)
* ``ImpactAdapter``    - ``src/shared/mission_impact`` (Belal)
* ``MLAdapter``        - ``src/ares_ml`` (ML anomaly detector, runs next to the rules)

Both are imported from a configurable folder, so each person's code stays in their own
branch until the branches are merged. If a module cannot be loaded the pipeline keeps
running and ``/api/status`` says why.
"""
from __future__ import annotations

import hashlib
import importlib
import logging
import sys
from pathlib import Path
from typing import Any, Callable

LOGGER = logging.getLogger("ares_backend")

# Belal's classifier picks the alert type from words in `rule` + `message`. The detector's
# and the monitor's texts do not always contain those words, so the rule id is mapped to
# the keywords that select the right impact sentence. Unlisted rules get the generic text.
RULE_TYPE_HINT = {
    "R1_KINEMATIC": "gps jump",
    "R5_GPS_EKF_DIV": "ekf divergence",
    "R6_DRIFT": "gps drift displacement",
    "R3_GPS_HEALTH": "invalid fix",
    "M1_COURSE_DEVIATION": "course deviation",
    "M2_GPS_STALE": "stale",
    "M3_GPS_INVALID_FIX": "invalid fix",
    "M4_LINK_LOSS": "link heartbeat",
}


def _prepend_path(path: Path | None) -> None:
    if path is not None and str(path) not in sys.path:
        sys.path.insert(0, str(path))


def restamp_alerts(alerts: list[Any], record: dict[str, Any], source: str) -> list[dict[str, Any]]:
    """Alert objects/dicts -> dicts on the telemetry clock.

    The detectors stamp alerts with the wall clock (time.time()). Everything else here (telemetry, the
    monitor's alerts) uses the record's own clock, which in a replay is a different year. Re-stamp each
    alert with the record that produced it, and keep the detector's own value for the audit.
    """
    record_ts = record.get("timestamp")
    out = []
    for alert in alerts:
        data = alert.to_dict() if hasattr(alert, "to_dict") else dict(alert)
        data.setdefault("source", source)
        if isinstance(record_ts, (int, float)) and not isinstance(record_ts, bool):
            data["detector_wall_timestamp"] = data.get("timestamp")
            data["timestamp"] = float(record_ts)
        out.append(data)
    return out


class DetectorAdapter:
    """Runs ``AnomalyDetector.process_frame`` on feed records."""

    def __init__(
        self,
        src_path: Path | None,
        vehicle_type: str = "plane",
        factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.src_path = src_path
        self.vehicle_type = vehicle_type
        self._factory = factory
        self._detector: Any = None
        self.loaded = False
        self.error: str | None = None
        self.frame_errors = 0
        self.last_frame_error: str | None = None
        self.alerts_emitted = 0
        self._last_record: dict[str, Any] | None = None
        self._load()

    def _load(self) -> None:
        try:
            if self._factory is None:
                if self.src_path is None:
                    raise FileNotFoundError("detector.src_path is not set")
                if not (self.src_path / "detection.py").is_file():
                    raise FileNotFoundError(f"detection.py not found in {self.src_path}")
                _prepend_path(self.src_path)
                module = importlib.import_module("detection")
                cls = module.AnomalyDetector
                self._factory = lambda vehicle: cls(vehicle_type=vehicle)
            self._detector = self._factory(self.vehicle_type)
            self.loaded = True
            self.error = None
        except Exception as exc:  # report, do not crash the API
            self.loaded = False
            self.error = f"{type(exc).__name__}: {exc}"
            LOGGER.error("Detector not available: %s", self.error)

    def reset(self) -> None:
        """Fresh detector state (a new flight starts)."""
        if self._factory is not None and self.loaded:
            try:
                self._detector = self._factory(self.vehicle_type)
            except Exception as exc:
                self.loaded = False
                self.error = f"{type(exc).__name__}: {exc}"

    def process(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.loaded or self._detector is None:
            return []
        try:
            alerts = self._detector.process_frame(dict(record))
        except Exception as exc:  # one bad record must not stop the demo
            self.frame_errors += 1
            self.last_frame_error = f"{type(exc).__name__}: {exc}"
            if self.frame_errors <= 3:
                LOGGER.warning("Detector rejected a record: %s", self.last_frame_error)
            return []
        self._last_record = record
        out = restamp_alerts(alerts, record, "ares_detector")
        self.alerts_emitted += len(out)
        return out

    def input_gaps(self) -> list[str]:
        """Rules whose inputs the telemetry feed does not carry, judged from the latest record.

        The detector silently defaults a missing roll or pitch to 0, so R7 would never fire and nothing would say so.
        """
        record = self._last_record
        if record is None:
            return []
        have = lambda *names: any(record.get(n) is not None for n in names)  # noqa: E731
        gaps = []
        if not (have("roll_deg", "roll") and have("pitch_deg", "pitch")):
            gaps.append("R7_ATTITUDE cannot fire: the feed has no roll or pitch (the detector treats them as 0)")
        if not have("baro_alt", "baro_alt_m"):
            gaps.append("R4_VERTICAL compares GPS altitude with alt_msl (EKF altitude), a proxy, not an independent barometer")
        return gaps

    def status(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "loaded": self.loaded,
            "error": self.error,
            "vehicle_type": self.vehicle_type,
            "frame_errors": self.frame_errors,
            "last_frame_error": self.last_frame_error,
            "events_emitted": self.alerts_emitted,
            "input_gaps": self.input_gaps(),
        }


class ImpactAdapter:
    """Adds ``affected_waypoint`` and ``impact`` to an alert using the mission's waypoints."""

    def __init__(self, src_path: Path | None, mission_file: Path | None) -> None:
        self.src_path = src_path
        self.mission_file = mission_file
        self.loaded = False
        self.error: str | None = None
        self._assess: Callable[..., dict[str, Any]] | None = None
        self.waypoints: list[Any] = []
        self.errors = 0
        self._load()

    def _load(self) -> None:
        try:
            if self.src_path is None:
                raise FileNotFoundError("mission_impact.src_path is not set")
            if not (self.src_path / "mission_impact").is_dir():
                raise FileNotFoundError(f"mission_impact package not found in {self.src_path}")
            if self.mission_file is None:
                raise FileNotFoundError("mission_file is not set")
            _prepend_path(self.src_path)
            module = importlib.import_module("mission_impact")
            self._assess = module.assess_mission_impact
            self.waypoints = list(module.load_mission_waypoints(self.mission_file))
            self.loaded = True
            self.error = None
        except Exception as exc:
            self.loaded = False
            self.error = f"{type(exc).__name__}: {exc}"
            LOGGER.error("Mission impact not available: %s", self.error)

    def mission(self) -> list[dict[str, Any]]:
        out = []
        for wp in self.waypoints:
            out.append({
                "index": getattr(wp, "index", len(out)),
                "name": getattr(wp, "name", ""),
                "lat": getattr(wp, "lat", None),
                "lon": getattr(wp, "lon", None),
                "alt_m": getattr(wp, "alt_m", None),
            })
        return out

    def enrich(self, alert: dict[str, Any], last_known: dict[str, Any] | None) -> dict[str, Any]:
        """Return ``{affected_waypoint, impact, affected_waypoint_reason?}`` for the alert."""
        if not self.loaded or self._assess is None:
            return {}
        ctx = alert.get("telemetry_context") or {}
        rule_id = str(alert.get("rule_id") or "")
        hint = RULE_TYPE_HINT.get(rule_id, "")
        view = {
            "alert_id": alert.get("alert_id"),
            "timestamp": alert.get("timestamp"),
            "rule": f"{alert.get('rule_name', '')} {hint}".strip(),
            "message": str(alert.get("description") or "").replace("(Heartbeat)", "").strip(),
            "severity": alert.get("severity"),
            "lat": ctx.get("lat"),
            "lon": ctx.get("lon"),
        }
        try:
            result = self._assess(view, self.waypoints, last_known)
        except Exception as exc:
            self.errors += 1
            LOGGER.warning("Mission impact failed: %s", exc)
            return {}
        return {k: result[k] for k in ("affected_waypoint", "affected_waypoint_reason", "impact") if k in result}

    def status(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "loaded": self.loaded,
            "error": self.error,
            "mission_file": str(self.mission_file) if self.mission_file else None,
            "waypoints": len(self.waypoints),
            "errors": self.errors,
        }


class MLAdapter:
    """Runs the ML anomaly detector (``ares_ml.MLDetector``) on feed records, next to the rule detector.

    The model is trained at start-up from normal-flight CSVs (about a second) or loaded from a model file.
    If numpy/scikit-learn are missing or training fails, the pipeline keeps running and ``/api/status``
    says why. Read-only, like everything here: it only returns alert dicts.
    """

    def __init__(
        self,
        method: str = "knn",
        normal_csvs: tuple[Path, ...] = (),
        model_file: Path | None = None,
        factory: Callable[[], Any] | None = None,
    ) -> None:
        self.method = method
        self.normal_csvs = tuple(normal_csvs)
        self.model_file = model_file
        self._factory = factory
        self._detector: Any = None
        self.loaded = False
        self.error: str | None = None
        self.frame_errors = 0
        self.last_frame_error: str | None = None
        self.alerts_emitted = 0
        self.train_info: dict[str, Any] = {}
        self.model_info: dict[str, Any] = {"source": None, "n_train": None, "sha256": None}
        self._load()

    def _load(self) -> None:
        try:
            if self._factory is None:
                from ares_ml.model import MLDetector, load_model, train_model
                if self.model_file is not None:
                    if not self.model_file.is_file():
                        raise FileNotFoundError(f"ML model file not found: {self.model_file}")
                    bundle = load_model(str(self.model_file))
                else:
                    import numpy as np
                    from ares_ml.train import airborne_matrix, read_csv
                    missing = [str(p) for p in self.normal_csvs if not p.is_file()]
                    if not self.normal_csvs or missing:
                        raise FileNotFoundError(f"normal-flight CSV(s) not found: {', '.join(missing) or '(none set)'}")
                    X = np.vstack([airborne_matrix(read_csv(p)) for p in self.normal_csvs])
                    if len(X) < 200:
                        raise ValueError(f"only {len(X)} airborne frames in the normal flights: too few to train")
                    bundle = train_model(X, method=self.method)
                self.train_info = {
                    "method": bundle.get("method"), "frames": bundle.get("n_train"),
                    "flights": len(self.normal_csvs) if self.model_file is None else None,
                    "warn": round(float(bundle.get("warn", 0.0)), 4), "crit": round(float(bundle.get("crit", 0.0)), 4),
                }
                self.model_info = {
                    "source": "file" if self.model_file is not None else "csv", "n_train": bundle.get("n_train"),
                    "sha256": hashlib.sha256(self.model_file.read_bytes()).hexdigest()[:12] if self.model_file is not None else None,
                }
                self._factory = lambda: MLDetector(bundle)
            self._detector = self._factory()
            self.loaded = True
            self.error = None
        except Exception as exc:  # report, do not crash the API
            self.loaded = False
            self.error = f"{type(exc).__name__}: {exc}"
            LOGGER.error("ML detector not available: %s", self.error)

    def reset(self) -> None:
        if self._factory is not None and self.loaded:
            try:
                self._detector = self._factory()
            except Exception as exc:
                self.loaded = False
                self.error = f"{type(exc).__name__}: {exc}"

    def process(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.loaded or self._detector is None:
            return []
        try:
            alerts = self._detector.process_frame(dict(record))
        except Exception as exc:  # one bad record must not stop the demo
            self.frame_errors += 1
            self.last_frame_error = f"{type(exc).__name__}: {exc}"
            if self.frame_errors <= 3:
                LOGGER.warning("ML detector rejected a record: %s", self.last_frame_error)
            return []
        out = restamp_alerts(alerts, record, "ares_ml")
        for data in out:
            # Same context fields the rule detector records, so the dashboard can show them.
            ctx = data.setdefault("telemetry_context", {})
            ctx.setdefault("alt_rel_m", record.get("alt_relative", record.get("alt")))
            ctx.setdefault("groundspeed_mps", record.get("groundspeed_fused", record.get("groundspeed")))
        self.alerts_emitted += len(out)
        return out

    def status(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "loaded": self.loaded,
            "error": self.error,
            "method": self.method,
            "model_file": str(self.model_file) if self.model_file else None,
            "normal_csvs": [p.name for p in self.normal_csvs],
            "trained": self.train_info,
            "model": self.model_info,
            "frame_errors": self.frame_errors,
            "last_frame_error": self.last_frame_error,
            "events_emitted": self.alerts_emitted,
        }
