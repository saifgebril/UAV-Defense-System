"""Regression tests for the findings of the line-by-line review (NEW-02, NEW-05, NEW-07)."""
from __future__ import annotations

from ares_backend.config import ApiConfig, load_config
from ares_backend.gui_api import GuiAdapter, OperatorLog, system_status
from conftest import alert_event, make_pipeline, telemetry_record


def test_incident_text_comes_from_the_latest_episode(config, tmp_path):
    pipe = make_pipeline(config)
    pipe.store.set_telemetry(telemetry_record(30))
    pipe.store.add_event(alert_event("A1", "TRIGGERED", severity="WARNING", description="first episode", t=1.0))
    pipe.store.add_event(alert_event("A1", "RESOLVED", severity="INFO", description="back to normal", t=2.0))
    pipe.store.add_event(alert_event("A2", "TRIGGERED", severity="WARNING", description="second episode", t=20.0))
    (inc,) = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl")).incidents()
    assert "second episode" in inc["plain_explanation"]
    assert inc["recommendation"]["why"] == "second episode"


def test_failing_detector_and_beacon_show_as_warnings():
    status = {"ingest": {"rejected_records": 0, "rejected_events": 0, "detector_errors": {"rules": 4, "ml": 0},
                         "last_reject": "rules detector: KeyError: x"},
              "beacon": {"enabled": True, "last_error": "OSError: unreachable"}}
    warnings = system_status(status)["warnings"]
    assert any("Detector call(s) failed" in w and "rules" in w and "ml" not in w.split("Last:")[0] for w in warnings)
    assert any("Ground beacon" in w for w in warnings)


def test_quiet_status_has_no_warnings():
    status = {"ingest": {"rejected_records": 0, "rejected_events": 0, "detector_errors": {"rules": 0, "ml": 0}},
              "beacon": {"enabled": False, "last_error": None}}
    assert system_status(status)["warnings"] == []


def test_api_defaults_are_local_and_closed(tmp_path):
    assert ApiConfig().host == "127.0.0.1" and ApiConfig().cors_origins == ()
    cfg_file = tmp_path / "backend.yaml"
    cfg_file.write_text("feed_dir: logs\n", encoding="utf-8")
    cfg = load_config(cfg_file)
    assert cfg.api.host == "127.0.0.1"
    assert cfg.api.cors_origins == ()
