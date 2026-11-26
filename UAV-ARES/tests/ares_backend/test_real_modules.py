"""Runs the real detector (Yassin) and mission impact (Belal) through the pipeline.

By default these use the vendored copies in vendor/ (see vendor/VENDOR.md). To test other copies set
ARES_DETECTOR_SRC (folder with detection.py) and MISSION_IMPACT_SRC (folder that contains the
mission_impact package). Skipped only if neither location exists.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from ares_backend.adapters import DetectorAdapter, ImpactAdapter
from ares_backend.config import BackendConfig, PipelineConfig
from ares_backend.pipeline import Pipeline
from conftest import ROOT, telemetry_record, write_jsonl

DETECTOR_SRC = Path(os.environ.get("ARES_DETECTOR_SRC", ROOT / "vendor" / "ares_anomaly_detector" / "src"))
IMPACT_SRC = Path(os.environ.get("MISSION_IMPACT_SRC", ROOT / "vendor" / "mission_impact" / "src" / "shared"))

pytestmark = pytest.mark.skipif(
    not ((DETECTOR_SRC / "detection.py").is_file() and (IMPACT_SRC / "mission_impact").is_dir()),
    reason="detector and/or mission_impact code not available (set ARES_DETECTOR_SRC, MISSION_IMPACT_SRC)",
)

MISSION = """QGC WPL 110
0\t1\t0\t16\t0\t0\t0\t0\t-35.363262\t149.165237\t584\t1
1\t0\t3\t16\t0\t0\t0\t0\t-35.3620\t149.1645\t60\t1
2\t0\t3\t16\t0\t0\t0\t0\t-35.3620\t149.1680\t60\t1
3\t0\t3\t16\t0\t0\t0\t0\t-35.3640\t149.1680\t60\t1
"""


def flight(seconds=40, jump=None):
    """A plane flying east at 20 m/s, 4 records per second, optionally with a raw-GPS jump."""
    rows = []
    for i in range(seconds * 4):
        t = i * 0.25
        lon = 149.1650 + (20.0 * t) / 91000.0
        row = telemetry_record(t, lat=-35.3625, lon=lon)
        row.update({"timestamp": 1_800_000_000.0 + t, "alt_relative": 60.0, "alt_msl": 644.0, "raw_alt": 644.0,
                    "vx": 0.0, "vy": 20.0, "groundspeed_fused": 20.0, "airspeed": 20.5, "eph": 1.0,
                    "gps_fix_type": 3, "satellites_visible": 10, "flight_mode": "CIRCLE"})
        if jump and jump[0] <= t <= jump[1]:
            row["raw_lat"] = row["lat"] + 0.001
            row["raw_lon"] = row["lon"] + 0.0008
        rows.append(row)
    return rows


@pytest.fixture
def real_pipeline(tmp_path):
    mission = tmp_path / "m.waypoints"
    mission.write_text(MISSION)
    logs = tmp_path / "logs"
    logs.mkdir()
    config = BackendConfig(feed_dir=logs, mission_file=mission, pipeline=PipelineConfig())
    detector = DetectorAdapter(DETECTOR_SRC, "plane")
    impact = ImpactAdapter(IMPACT_SRC, mission)
    assert detector.loaded, detector.error
    assert impact.loaded, impact.error
    return Pipeline(config, detector=detector, impact=impact), logs


def test_clean_flight_raises_no_alerts(real_pipeline) -> None:
    pipe, logs = real_pipeline
    write_jsonl(logs / "telemetry_feed_a.jsonl", flight())
    pipe.step()
    assert pipe.store.records_total == 160
    assert pipe.store.alerts() == []
    assert pipe.detector.frame_errors == 0


def test_gps_jump_is_detected_and_located_on_the_mission(real_pipeline) -> None:
    pipe, logs = real_pipeline
    write_jsonl(logs / "telemetry_feed_a.jsonl", flight(jump=(20.0, 30.0)))
    pipe.step()
    alerts = pipe.store.alerts()
    rules = {a["rule_id"] for a in alerts}
    assert {"R1_KINEMATIC", "R5_GPS_EKF_DIV"} <= rules
    for alert in alerts:
        assert alert["source"] == "ares_detector"
        assert alert["affected_waypoint"]["name"] in {"HOME", "WP1", "WP2", "WP3"}
        assert alert["impact"]
    r1 = next(a for a in alerts if a["rule_id"] == "R1_KINEMATIC")
    assert "spoofed" in r1["impact"]  # classified as a GPS jump, not the generic text
    r5 = next(a for a in alerts if a["rule_id"] == "R5_GPS_EKF_DIV")
    assert "disagrees with GPS" in r5["impact"]  # classified as EKF divergence


def test_mission_endpoint_data(real_pipeline) -> None:
    pipe, _ = real_pipeline
    names = [w["name"] for w in pipe.impact.mission()]
    assert names == ["HOME", "WP1", "WP2", "WP3"]


def test_missing_modules_are_reported_not_fatal(tmp_path) -> None:
    detector = DetectorAdapter(tmp_path / "nowhere", "plane")
    impact = ImpactAdapter(tmp_path / "nowhere", tmp_path / "m.waypoints")
    assert not detector.loaded and "detection.py not found" in detector.error
    assert not impact.loaded and "not found" in impact.error
    assert detector.process({"a": 1}) == []
    assert impact.enrich({"rule_id": "R1_KINEMATIC"}, None) == {}


def test_detector_repeat_text_does_not_turn_an_alert_into_link_loss(real_pipeline) -> None:
    """The detector's ACTIVE texts start with '(Heartbeat)'; the classifier must not read that as link loss."""
    pipe, _ = real_pipeline
    active = {
        "alert_id": "ALT-X", "timestamp": 1.0, "flight_time_s": 20.0, "state": "ACTIVE", "rule_id": "R1_KINEMATIC",
        "rule_name": "GPS_Kinematic_Implied_Velocity", "severity": "CRITICAL", "confidence": 0.9,
        "description": "(Heartbeat) Implied GPS velocity 80.0 m/s exceeds limit.",
        "telemetry_context": {"lat": -35.3625, "lon": 149.1660}, "metrics": {}, "mitigation_hint": "",
    }
    result = pipe.impact.enrich(active, None)
    assert "link" not in result["impact"].lower() and "spoofed" in result["impact"]
