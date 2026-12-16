from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Protocol

from .beacon import GroundBeacon
from .adapters import DetectorAdapter, ImpactAdapter, MLAdapter
from .config import BackendConfig
from .store import RESOLVED, StateStore
from .tail import JsonlTailer

LOGGER = logging.getLogger("ares_backend")

MONITOR_SOURCE = "course_monitor"
# Timestamps outside this range (or NaN/inf) are rejected on ingest: they broke the dashboard snapshot (audit B-02).
_TS_MIN, _TS_MAX = 0.0, 32_503_680_000.0  # 1970 .. year 3000
_LOGGED_REJECTS = 5  # only the first few rejects are logged in full; all are counted in /api/status


def _check_timestamp(item: dict[str, Any], kind: str) -> None:
    ts = item.get("timestamp")
    if ts is None:
        return
    try:
        value = float(ts)
    except (TypeError, ValueError):
        raise ValueError(f"{kind} timestamp is not a number: {ts!r}") from None
    if not math.isfinite(value) or not _TS_MIN <= value <= _TS_MAX:
        raise ValueError(f"{kind} timestamp out of range: {ts!r}")
    item["timestamp"] = value


def _finite_fields(record: dict[str, Any]) -> dict[str, Any]:
    """NaN/inf cannot be written as JSON and break the dashboard: make them missing values."""
    return {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in record.items()}


class _Detector(Protocol):
    def process(self, record: dict[str, Any]) -> list[dict[str, Any]]: ...
    def reset(self) -> None: ...
    def status(self) -> dict[str, Any]: ...


class Pipeline:
    """Feed record -> rule detector + ML detector -> mission impact -> store.

    ``step()`` does one poll cycle (used directly by the tests); ``start()`` runs it in a
    background thread every ``poll_interval_s``.
    """

    def __init__(
        self,
        config: BackendConfig,
        *,
        detector: _Detector | None = None,
        impact: ImpactAdapter | None = None,
        ml: _Detector | None = None,
        store: StateStore | None = None,
        beacon: GroundBeacon | None = None,
    ) -> None:
        self.config = config
        self.store = store or StateStore(config.pipeline.max_alerts, config.pipeline.max_track_points)
        self.detector = detector
        if self.detector is None and config.detector.enabled:
            self.detector = DetectorAdapter(config.detector.src_path, config.detector.vehicle_type)
        self.ml = ml
        if self.ml is None and config.ml.enabled:
            self.ml = MLAdapter(config.ml.method, config.ml.normal_csvs, config.ml.model_file)
        self.impact = impact
        if self.impact is None and config.mission_impact.enabled:
            self.impact = ImpactAdapter(config.mission_impact.src_path, config.mission_file)
        self.beacon = beacon or GroundBeacon(config.beacon)
        self._feed = JsonlTailer(config.feed_dir, "telemetry_feed_*.jsonl")
        self._alerts = JsonlTailer(config.feed_dir, "alerts_*.jsonl")
        self._seen_run = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.started_at = time.time()
        self.cycles = 0
        self.last_error: str | None = None
        self.rejected_records = 0
        self.rejected_events = 0
        self.last_reject: str | None = None
        self.detector_errors = {"rules": 0, "ml": 0}
        self._lock = threading.RLock()

    # -- one cycle -----------------------------------------------------------------
    def step(self) -> int:
        with self._lock:
            return self._step()

    def _step(self) -> int:
        self.cycles += 1
        records, new_run = self._feed.poll()
        if new_run:
            if self._seen_run and self.config.pipeline.reset_on_new_run:
                LOGGER.info("New feed file %s: starting a fresh run", self._feed.current)
                self.store.reset()
                self._reset_detectors()
            self._seen_run = True
        # Each record and event is handled on its own: one malformed item is counted and skipped instead of
        # aborting the cycle. The tailer has already moved past the batch, so an abort lost every later
        # alert in it for good (audit B-03).
        for record in records:
            try:
                self._handle_record(record)
            except Exception as exc:
                self._reject("record", record, exc)
        monitor_events, _ = self._alerts.poll()
        for event in monitor_events:
            try:
                self._handle_alert(event)
            except Exception as exc:
                self._reject("event", event, exc)
        return len(records) + len(monitor_events)

    def _reject(self, kind: str, item: Any, exc: Exception) -> None:
        if kind == "record":
            self.rejected_records += 1
        else:
            self.rejected_events += 1
        self.last_reject = f"{kind}: {type(exc).__name__}: {exc}"
        if self.rejected_records + self.rejected_events <= _LOGGED_REJECTS:
            LOGGER.warning("Rejected %s %r: %s", kind, item, self.last_reject)

    def _handle_record(self, record: dict[str, Any]) -> None:
        _check_timestamp(record, "record")
        record = _finite_fields(record)
        self.store.set_telemetry(record)
        for name, det in (("rules", self.detector), ("ml", self.ml)):
            if det is None:
                continue
            try:
                alerts = det.process(record)
            except Exception as exc:
                self.detector_errors[name] += 1
                self.last_reject = f"{name} detector: {type(exc).__name__}: {exc}"
                continue
            for alert in alerts:
                try:
                    self._handle_alert(alert)
                except Exception as exc:
                    self._reject("event", alert, exc)

    def _reset_detectors(self) -> None:
        for det in (self.detector, self.ml):
            if det is not None:
                det.reset()

    def _handle_alert(self, alert: dict[str, Any]) -> None:
        _check_timestamp(alert, "event")
        event = dict(alert)
        event.setdefault("source", MONITOR_SOURCE)
        if self.impact is not None:
            # The impact is worked out once, when the alert first appears. Repeats (ACTIVE) and the
            # resolution inherit it: the type of an alert does not change, and the detector's
            # repeat texts start with "(Heartbeat)", which the classifier would read as link loss.
            previous = self.store.episode(str(event.get("alert_id")))
            if previous is not None and "impact" in previous:
                for key in ("affected_waypoint", "affected_waypoint_reason", "impact"):
                    if key in previous:
                        event[key] = previous[key]
            elif event.get("state") != RESOLVED:
                telemetry, _, _ = self.store.telemetry()
                last_known = None
                if (
                    telemetry
                    and telemetry.get("lat") is not None
                    and telemetry.get("lon") is not None
                    and not (telemetry["lat"] == 0 and telemetry["lon"] == 0)  # (0, 0) = no position yet
                ):
                    last_known = {"lat": telemetry["lat"], "lon": telemetry["lon"]}
                event.update(self.impact.enrich(event, last_known))
        self.store.add_event(event)

    # -- thread --------------------------------------------------------------------
    def start(self) -> None:
        self.beacon.start()
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ares-pipeline", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
                self.last_error = None
            except Exception as exc:  # keep the demo alive; the error shows in /api/status
                self.last_error = f"{type(exc).__name__}: {exc}"
                LOGGER.exception("Pipeline cycle failed")
            self._stop.wait(self.config.pipeline.poll_interval_s)

    def stop(self) -> None:
        self.beacon.stop()
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def reset(self) -> None:
        """Clear the dashboard state (does not touch the aircraft or the files)."""
        with self._lock:
            self.store.reset()
            self._reset_detectors()

    # -- status --------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        telemetry, age, _ = self.store.telemetry()
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "uptime_s": round(time.time() - self.started_at, 1),
            "cycles": self.cycles,
            "last_error": self.last_error,
            "feed_dir": str(self.config.feed_dir),
            "feed_file": str(self._feed.current) if self._feed.current else None,
            "alerts_file": str(self._alerts.current) if self._alerts.current else None,
            "records_total": self.store.records_total,
            "telemetry_age_s": None if age is None else round(age, 2),
            "vehicle_type": (telemetry or {}).get("vehicle_type"),
            "bad_lines": self._feed.bad_lines + self._alerts.bad_lines,
            "ingest": {"rejected_records": self.rejected_records, "rejected_events": self.rejected_events,
                       "last_reject": self.last_reject, "detector_errors": dict(self.detector_errors)},
            "alerts_total": len(self.store.alerts()),
            "alerts_active": self.store.active_count(),
            "run_id": self.store.run_id,
            "detector": self.detector.status() if self.detector is not None else {"enabled": False},
            "ml": self.ml.status() if self.ml is not None else {"enabled": False},
            "mission_impact": self.impact.status() if self.impact is not None else {"enabled": False},
            "beacon": self.beacon.status(),
        }
