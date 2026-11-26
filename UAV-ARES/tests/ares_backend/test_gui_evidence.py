"""Regression: incident evidence must keep the measured value after the alert resolves."""
from __future__ import annotations

from ares_backend.gui_api import GuiAdapter, OperatorLog
from conftest import make_pipeline


def _ev(state, severity, t, observed):
    return {
        "alert_id": "ALT-R", "timestamp": t, "flight_time_s": t, "state": state,
        "rule_id": "M1_COURSE_DEVIATION", "rule_name": "Course deviation", "severity": severity,
        "confidence": 0.9, "description": "off course",
        "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": -35.3, "lon": 149.1,
                              "alt_rel_m": 60.0, "groundspeed_mps": 22.0},
        "metrics": {"observed_value": observed, "baseline_threshold": 30.0, "unit": "m",
                    "consecutive_violations": 1},
        "mitigation_hint": "", "source": "course_monitor",
    }


def test_evidence_survives_resolution(config, tmp_path):
    pipe = make_pipeline(config)
    pipe.store.add_event(_ev("TRIGGERED", "WARNING", 100.0, 38.9))
    pipe.store.add_event(_ev("RESOLVED", "INFO", 110.0, None))
    adapter = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"))
    inc = adapter.incidents()[0]
    assert inc["status"] == "RESOLVED"
    assert inc["evidence"]["observed_value"] == 38.9
    assert inc["evidence"]["threshold"] == 30.0
    assert inc["evidence"]["unit"] == "m"
