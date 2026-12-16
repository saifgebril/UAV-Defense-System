"""Integration tests: the real vendored detector and mission-impact modules, through the real pipeline.

Inputs are Yassin's real flights (vendor/ares_anomaly_detector/data/processed). Nothing here fakes a detection:
the rule ids, evidence and timestamps checked below come from the vendored detector.
"""
from __future__ import annotations

import csv
import json
import time
from dataclasses import replace
from pathlib import Path

import pytest

from ares_backend.adapters import DetectorAdapter, ImpactAdapter
from ares_backend.config import BackendConfig, PipelineConfig
from ares_backend.gui_api import GuiAdapter, OperatorLog
from ares_backend.pipeline import Pipeline
from conftest import ROOT, make_pipeline, telemetry_record, write_jsonl

DETECTOR_SRC = ROOT / "vendor" / "ares_anomaly_detector" / "src"
IMPACT_SRC = ROOT / "vendor" / "mission_impact" / "src" / "shared"
DATA = ROOT / "vendor" / "ares_anomaly_detector" / "data" / "processed"
MISSION = ROOT / "examples" / "demo_course.waypoints"

pytestmark = pytest.mark.skipif(
    not ((DETECTOR_SRC / "detection.py").is_file() and (IMPACT_SRC / "mission_impact").is_dir() and DATA.is_dir()),
    reason="vendored detector / mission-impact code not available",
)

FEED_NAME = "telemetry_feed_20260101_000000.jsonl"


def load_rows(csv_name: str) -> list[dict]:
    """CSV flight -> feed records (same field names the monitor writes)."""
    rows = []
    with open(DATA / f"{csv_name}.csv", encoding="utf-8") as fh:
        for raw in csv.DictReader(fh):
            rec = {"schema": "ares.telemetry/1", "vehicle_type": "plane", "sysid": 1}
            for key, value in raw.items():
                if key == "flight_mode":
                    rec[key] = value
                elif key == "is_armed":
                    rec[key] = 1 if value in ("True", "1", "true") else 0
                else:
                    try:
                        rec[key] = float(value) if value != "" else None
                    except ValueError:
                        rec[key] = value
            rec["armed"] = bool(rec["is_armed"])
            rec["alt"], rec["groundspeed"], rec["satellites"] = (
                rec.get("alt_relative"), rec.get("groundspeed_fused"), rec.get("satellites_visible"))
            rows.append(rec)
    return rows


def real_pipeline(feed_dir: Path) -> Pipeline:
    config = BackendConfig(feed_dir=feed_dir, mission_file=MISSION, pipeline=PipelineConfig())
    detector = DetectorAdapter(DETECTOR_SRC, "plane")
    impact = ImpactAdapter(IMPACT_SRC, MISSION)
    assert detector.loaded, detector.error
    assert impact.loaded, impact.error
    return Pipeline(config, detector=detector, impact=impact)


def run_flight(tmp_path, csv_name: str):
    feed_dir = tmp_path / "logs"
    feed_dir.mkdir()
    rows = load_rows(csv_name)
    write_jsonl(feed_dir / FEED_NAME, rows)
    pipe = real_pipeline(feed_dir)
    for _ in range(100):
        pipe.step()
        if pipe.store.records_total >= len(rows):
            break
    assert pipe.store.records_total == len(rows)
    adapter = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"), mission_file=MISSION)
    return pipe, adapter, rows


def rule_ids(adapter: GuiAdapter) -> set[str]:
    return {i["rule_id"] for i in adapter.incidents()}


# -- detections by the real engine -------------------------------------------------------------
def test_normal_flight_raises_nothing(tmp_path):
    pipe, adapter, _ = run_flight(tmp_path, "normal_flight_01")
    assert adapter.incidents() == []
    assert pipe.detector.alerts_emitted == 0 and pipe.detector.frame_errors == 0


@pytest.mark.parametrize("csv_name, expected", [
    ("attack_flight_sc01", {"R1_KINEMATIC", "R5_GPS_EKF_DIV", "R6_DRIFT"}),
    ("attack_flight_sc01b_drift", {"R6_DRIFT"}),
    ("attack_flight_sc02_health", {"R3_GPS_HEALTH"}),
])
def test_attack_scenarios_raise_the_documented_rules(tmp_path, csv_name, expected):
    pipe, adapter, _ = run_flight(tmp_path, csv_name)
    assert rule_ids(adapter) == expected
    assert pipe.detector.frame_errors == 0


def test_evidence_and_severity_reach_the_incident(tmp_path):
    _, adapter, _ = run_flight(tmp_path, "attack_flight_sc01")
    r1 = next(i for i in adapter.incidents() if i["rule_id"] == "R1_KINEMATIC")
    assert r1["severity"] == "CRITICAL"
    assert r1["evidence"]["observed_value"] >= 55.0 and r1["evidence"]["unit"] == "m/s"   # R1 critical tripwire
    assert r1["evidence"]["threshold"] == 55.0
    assert r1["member_events"] and all(e["rule_id"] == "R1_KINEMATIC" for e in r1["member_events"])
    assert r1["vehicle_state_at_trigger"]["armed"] is True


def test_mission_impact_reaches_the_dashboard_incident(tmp_path):
    _, adapter, _ = run_flight(tmp_path, "attack_flight_sc01")
    inc = {i["rule_id"]: i for i in adapter.incidents()}
    assert "spoofed" in inc["R1_KINEMATIC"]["plain_explanation"]              # impact sentence from Belal's module
    assert "Navigation solution disagrees" in inc["R5_GPS_EKF_DIV"]["plain_explanation"]
    assert inc["R1_KINEMATIC"]["location"]["area_label"] != ""                # nearest waypoint name
    assert inc["R1_KINEMATIC"]["recommendation"]["what_to_do"].startswith("Review: ")


# -- timeline (the replay/wall-clock bug) ------------------------------------------------------
def test_detector_alerts_use_the_telemetry_clock_not_the_wall_clock(tmp_path):
    pipe, adapter, rows = run_flight(tmp_path, "attack_flight_sc01")
    first, last = rows[0]["timestamp"], rows[-1]["timestamp"]
    events = pipe.store.events_since(0, limit=100000)
    assert events
    for ev in events:
        assert first <= ev["timestamp"] <= last, "alert timestamp is outside the recording's own timeline"
        assert abs(ev["detector_wall_timestamp"] - time.time()) < 600     # the detector's own value is kept
    for inc in adapter.incidents():
        assert inc["first_detected_utc"].startswith("2026-11")            # recording date, not today
        assert inc["incident_id"].startswith("INC-2026-")


def test_no_duplicate_trigger_or_resolution_events(tmp_path):
    pipe, _, _ = run_flight(tmp_path, "attack_flight_sc01")
    seen = {}
    for ev in pipe.store.events_since(0, limit=100000):
        if ev["state"] in ("TRIGGERED", "RESOLVED"):
            key = (ev["alert_id"], ev["state"])
            seen[key] = seen.get(key, 0) + 1
    assert seen and all(n == 1 for n in seen.values())


def test_resolved_incidents_keep_no_active_risk(tmp_path):
    _, adapter, _ = run_flight(tmp_path, "attack_flight_sc01")
    resolved = [i for i in adapter.incidents() if i["status"] == "RESOLVED"]
    assert resolved
    for inc in resolved:
        assert inc["risk_assessment"]["components"]["A"] == 0.1
        assert inc["risk_assessment"]["safety_floor_applied"] is False
        assert inc["risk_assessment"]["components"]["P"] == 0.0


# -- adapter behaviour ---------------------------------------------------------------------------
class _FakeAlert:
    def __init__(self, ts):
        self._ts = ts

    def to_dict(self):
        return {"alert_id": "A", "timestamp": self._ts, "flight_time_s": 5.0, "state": "TRIGGERED",
                "rule_id": "R1_KINEMATIC", "severity": "CRITICAL"}


class _FakeDetector:
    def __init__(self, vehicle_type="plane"):
        pass

    def process_frame(self, row):
        return [_FakeAlert(1_700_000_000.0)]


def test_restamp_keeps_the_detectors_own_time():
    adapter = DetectorAdapter(None, "plane", factory=lambda v: _FakeDetector(v))
    out = adapter.process({"timestamp": 1_800_000_000.5})[0]
    assert out["timestamp"] == 1_800_000_000.5
    assert out["detector_wall_timestamp"] == 1_700_000_000.0
    assert out["flight_time_s"] == 5.0


def test_record_without_a_timestamp_leaves_the_alert_untouched():
    adapter = DetectorAdapter(None, "plane", factory=lambda v: _FakeDetector(v))
    out = adapter.process({"lat": 1.0})[0]
    assert out["timestamp"] == 1_700_000_000.0 and "detector_wall_timestamp" not in out


def test_input_gaps_are_reported_not_hidden():
    adapter = DetectorAdapter(None, "plane", factory=lambda v: _FakeDetector(v))
    assert adapter.status()["input_gaps"] == []                        # nothing seen yet
    adapter.process({"timestamp": 1.0, "lat": 1.0})                     # a live-monitor style record
    gaps = " | ".join(adapter.status()["input_gaps"])
    assert "R7_ATTITUDE cannot fire" in gaps and "R4_VERTICAL" in gaps
    adapter.process({"timestamp": 2.0, "roll_deg": 1.0, "pitch_deg": 2.0, "baro_alt": 100.0})
    assert adapter.status()["input_gaps"] == []


def test_live_monitor_feed_has_no_roll_pitch_so_r7_is_reported_unavailable(tmp_path, config):
    """feed.py now carries roll and pitch (and baro_alt), so R7 can run live; a record WITHOUT them still reports the gap."""
    feed_src = (ROOT / "src" / "course_monitor" / "feed.py").read_text(encoding="utf-8")
    assert "roll_deg" in feed_src and "pitch_deg" in feed_src and "baro_alt" in feed_src
    pipe = real_pipeline(tmp_path)
    pipe.detector.process(telemetry_record(0.0, timestamp=1.8e9))
    assert any("R7_ATTITUDE" in g for g in pipe.detector.status()["input_gaps"])


# -- link loss and recovery, lifecycle and persistence ---------------------------------------
def _m4(state, severity, t):
    return {"alert_id": "ALT-M4", "timestamp": t, "flight_time_s": t, "state": state, "rule_id": "M4_LINK_LOSS",
            "rule_name": "Telemetry link loss", "severity": severity, "confidence": 1.0, "description": "no messages",
            "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": -35.36, "lon": 149.16,
                                  "alt_rel_m": 60.0, "groundspeed_mps": 22.0},
            "metrics": {"observed_value": 5.0, "baseline_threshold": 3.0, "unit": "s", "consecutive_violations": 1},
            "mitigation_hint": "", "source": "course_monitor"}


def test_link_loss_and_recovery(config, tmp_path):
    pipe = make_pipeline(config)
    adapter = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"))
    pipe.store.set_telemetry(telemetry_record(0.0))
    assert adapter.vehicle_state()["link_state"] == "HEALTHY"

    pipe.store.add_event(_m4("TRIGGERED", "CRITICAL", 100.0))                # the monitor reports link loss
    pipe.store.add_event(_m4("ACTIVE", "CRITICAL", 130.0))
    assert adapter.vehicle_state()["link_state"] == "CRITICAL_OUTAGE"
    inc = adapter.incidents()[0]
    assert inc["status"] == "OPEN" and inc["severity"] == "CRITICAL"
    assert inc["risk_assessment"]["components"]["C"] == 1.0                  # link term of the risk score

    pipe.store.set_telemetry(telemetry_record(1.0))                          # telemetry returns
    pipe.store.add_event(_m4("RESOLVED", "INFO", 140.0))
    assert adapter.vehicle_state()["link_state"] == "HEALTHY"
    inc = adapter.incidents()[0]
    assert inc["status"] == "RESOLVED"
    assert inc["risk_assessment"]["components"]["C"] == 0.0 and inc["risk_assessment"]["components"]["A"] == 0.1


def test_acknowledge_in_the_middle_of_a_real_attack_survives_a_restart(tmp_path):
    rows = load_rows("attack_flight_sc01b_drift")
    feed_dir = tmp_path / "logs"
    feed_dir.mkdir()
    feed = feed_dir / FEED_NAME
    ops_path = tmp_path / "ops" / "operator_actions.jsonl"

    pipe = real_pipeline(feed_dir)
    adapter = GuiAdapter(pipe, OperatorLog(ops_path), mission_file=MISSION)
    fed, target = 0, None
    while fed < len(rows) and target is None:                                # feed the flight in small chunks
        chunk = rows[fed:fed + 20]
        write_jsonl(feed, chunk, append=fed > 0)
        fed += len(chunk)
        pipe.step()
        target = next((i for i in adapter.incidents() if i["rule_id"] == "R6_DRIFT" and i["status"] == "OPEN"), None)
    assert target is not None, "R6 never became active in the drift scenario"
    assert target["severity"] == "WARNING"

    acked = adapter.acknowledge(target["incident_id"], __import__("ares_backend.gui_api", fromlist=["AckBody"]).AckBody(operator_id="OP-1"))
    assert acked["status"] == "ACKNOWLEDGED"

    # restart: a new process, the same feed file (replayed from the start) and the same audit log
    pipe2 = real_pipeline(feed_dir)
    adapter2 = GuiAdapter(pipe2, OperatorLog(ops_path), mission_file=MISSION)
    for _ in range(20):
        pipe2.step()
        if pipe2.store.records_total >= fed:
            break
    again = next(i for i in adapter2.incidents() if i["rule_id"] == "R6_DRIFT")
    assert again["incident_id"] == target["incident_id"]
    assert again["status"] == "ACKNOWLEDGED" and again["acknowledged_by"] == "OP-1"
    assert again["new_activity_since_ack"] is False

    # the rest of the attack arrives: the incident keeps its acknowledgement history and ends resolved
    write_jsonl(feed, rows[fed:], append=True)
    for _ in range(100):
        pipe2.step()
        if pipe2.store.records_total >= len(rows):
            break
    final = next(i for i in adapter2.incidents() if i["rule_id"] == "R6_DRIFT")
    assert final["new_activity_since_ack"] is True
    if final["status"] == "RESOLVED":
        assert final["risk_assessment"]["components"]["A"] == 0.1
