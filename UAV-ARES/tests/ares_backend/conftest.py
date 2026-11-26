from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for entry in (ROOT / "src",):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from ares_backend.config import BackendConfig, PipelineConfig  # noqa: E402
from ares_backend.pipeline import Pipeline  # noqa: E402


@pytest.fixture
def feed_dir(tmp_path) -> Path:
    path = tmp_path / "logs"
    path.mkdir()
    return path


@pytest.fixture
def config(feed_dir) -> BackendConfig:
    return BackendConfig(feed_dir=feed_dir, pipeline=PipelineConfig(poll_interval_s=0.05))


def telemetry_record(t: float = 0.0, lat: float = -35.363, lon: float = 149.165, **extra) -> dict:
    record = {
        "schema": "ares.telemetry/1", "timestamp": 1_800_000_000.0 + t, "relative_time_sec": t,
        "vehicle_type": "plane", "flight_mode": "AUTO", "is_armed": 1, "armed": True,
        "lat": lat, "lon": lon, "alt_relative": 60.0, "groundspeed_fused": 20.0, "airspeed": 21.0,
        "raw_lat": lat, "raw_lon": lon, "gps_fix_type": 3, "satellites_visible": 10, "eph": 1.0,
        "course_status": "OK", "cross_track_m": 2.0,
    }
    record.update(extra)
    return record


def alert_event(alert_id: str, state: str, rule_id: str = "R1_KINEMATIC", *, severity: str = "CRITICAL",
                lat: float | None = -35.362, lon: float | None = 149.166, t: float = 10.0,
                description: str = "Implied GPS velocity 80.0 m/s exceeds limit.", source: str | None = None) -> dict:
    event = {
        "alert_id": alert_id, "timestamp": 1_800_000_000.0 + t, "flight_time_s": t, "state": state,
        "rule_id": rule_id, "rule_name": "GPS_Kinematic_Implied_Velocity", "severity": severity,
        "confidence": 0.9, "description": description,
        "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": lat, "lon": lon,
                              "alt_rel_m": 60.0, "groundspeed_mps": 20.0},
        "metrics": {"observed_value": 80.0, "baseline_threshold": 55.0, "unit": "m/s", "consecutive_violations": 2},
        "mitigation_hint": "Kinematic jump detected.",
    }
    if source:
        event["source"] = source
    return event


def write_jsonl(path: Path, rows: list[dict], *, append: bool = False) -> None:
    with open(path, "a" if append else "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


class StubDetector:
    """Raises an alert when a record's groundspeed exceeds 50 m/s, resolves when it drops."""

    def __init__(self) -> None:
        self.resets = 0
        self.active = False
        self.fail_on: float | None = None

    def process(self, record):
        if self.fail_on is not None and record.get("relative_time_sec") == self.fail_on:
            raise KeyError("airspeed")
        speed = record.get("groundspeed_fused", 0)
        t = record.get("relative_time_sec", 0.0)
        if speed > 50 and not self.active:
            self.active = True
            return [alert_event("ALT-STUB", "TRIGGERED", t=t, lat=record["lat"], lon=record["lon"],
                                source="ares_detector")]
        if speed <= 50 and self.active:
            self.active = False
            return [alert_event("ALT-STUB", "RESOLVED", severity="INFO", t=t, lat=record["lat"],
                                lon=record["lon"], source="ares_detector")]
        return []

    def reset(self) -> None:
        self.resets += 1
        self.active = False

    def status(self) -> dict:
        return {"enabled": True, "loaded": True}


def make_pipeline(config, detector=None, impact=None) -> Pipeline:
    return Pipeline(config, detector=detector or StubDetector(), impact=impact or StubImpact())


def feed_file(config, name="telemetry_feed_a.jsonl"):
    return config.feed_dir / name


class StubImpact:
    loaded = True

    def __init__(self) -> None:
        self.calls: list[tuple[dict, dict | None]] = []

    def enrich(self, alert, last_known):
        self.calls.append((alert, last_known))
        return {"affected_waypoint": {"index": 1, "name": "WP1", "distance_m": 12.0},
                "impact": f"impact of {alert['rule_id']}"}

    def mission(self):
        return [{"index": 0, "name": "HOME", "lat": -35.363, "lon": 149.165, "alt_m": 0.0},
                {"index": 1, "name": "WP1", "lat": -35.362, "lon": 149.166, "alt_m": 60.0}]

    def status(self):
        return {"enabled": True, "loaded": True}


def make_pipeline(config, detector=None, impact=None) -> Pipeline:
    return Pipeline(config, detector=detector or StubDetector(), impact=impact or StubImpact())


def feed_file(config, name="telemetry_feed_a.jsonl"):
    return config.feed_dir / name
