"""ML anomaly detector (src/ares_ml) wired into the backend pipeline and the dashboard snapshot.

The real-model tests need numpy + scikit-learn (requirements-ml.txt) and are skipped without them.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ares_backend.adapters import MLAdapter
from ares_backend.config import BackendConfig, ConfigError, MLConfig, PipelineConfig, build_config
from ares_backend.gui_api import GuiAdapter, OperatorLog
from ares_backend.pipeline import Pipeline
from conftest import ROOT, telemetry_record

NORMAL_CSV = ROOT / "vendor" / "ares_anomaly_detector" / "data" / "processed" / "normal_flight_01.csv"
DEMO = ROOT / "results" / "demo_real"


# -- config -------------------------------------------------------------------------
def test_ml_config_defaults_off(tmp_path):
    cfg = build_config({"feed_dir": "logs"}, tmp_path)
    assert cfg.ml.enabled is False


def test_ml_config_parsed(tmp_path):
    cfg = build_config({"feed_dir": "logs", "ml": {"enabled": True, "method": "lof", "normal_csvs": ["a.csv", "b.csv"]}},
                       tmp_path)
    assert cfg.ml.enabled and cfg.ml.method == "lof"
    assert [p.name for p in cfg.ml.normal_csvs] == ["a.csv", "b.csv"]


@pytest.mark.parametrize("ml, msg", [
    ({"enabled": True}, "neither"),
    ({"method": "svm"}, "ml.method"),
    ({"normal_csvs": "a.csv"}, "list"),
    ({"oops": 1}, "unknown key"),
])
def test_ml_config_errors(tmp_path, ml, msg):
    with pytest.raises(ConfigError, match=msg):
        build_config({"feed_dir": "logs", "ml": ml}, tmp_path)


# -- adapter with a fake model (no scikit-learn needed) -------------------------------
class FakeML:
    def process_frame(self, row):
        if row.get("relative_time_sec") == 2.0:
            return [{"alert_id": "ML-1", "timestamp": 99.0, "state": "TRIGGERED", "rule_id": "ML_ANOMALY",
                     "rule_name": "ML_KNN_Anomaly_Score", "severity": "WARNING", "description": "unlike normal",
                     "telemetry_context": {"lat": row["lat"], "lon": row["lon"]},
                     "metrics": {"observed_value": 3.0, "baseline_threshold": 1.0, "unit": "score",
                                 "features": {"eph": 9.0, "gps_ekf_div_m": 120.0},
                                 "feature_deviation": {"eph": 0.5, "gps_ekf_div_m": 23.0}}}]
        return []


def test_adapter_restamps_and_labels():
    ml = MLAdapter(factory=FakeML)
    assert ml.loaded
    assert ml.process(telemetry_record(1.0)) == []
    [alert] = ml.process(telemetry_record(2.0))
    assert alert["source"] == "ares_ml"
    assert alert["timestamp"] == 1_800_000_002.0 and alert["detector_wall_timestamp"] == 99.0
    assert alert["telemetry_context"]["alt_rel_m"] == 60.0
    assert alert["telemetry_context"]["groundspeed_mps"] == 20.0


def test_adapter_bad_frame_does_not_raise():
    class Broken:
        def process_frame(self, row):
            raise ValueError("bad")
    ml = MLAdapter(factory=Broken)
    assert ml.process(telemetry_record(1.0)) == []
    assert ml.status()["frame_errors"] == 1


def test_missing_training_data_is_reported_not_fatal(tmp_path, config):
    ml = MLAdapter("knn", (tmp_path / "missing.csv",))
    assert not ml.loaded and "not found" in ml.error
    pipe = Pipeline(config, ml=ml)
    assert pipe.status()["ml"]["loaded"] is False
    pipe.step()  # keeps running


def test_ml_incident_in_snapshot(tmp_path, config, feed_dir):
    pipe = Pipeline(config, ml=MLAdapter(factory=FakeML))
    with (feed_dir / "telemetry_feed_1.jsonl").open("w") as fh:
        for t in (1.0, 2.0, 3.0):
            fh.write(json.dumps(telemetry_record(t)) + "\n")
    pipe.step()
    adapter = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"))
    [inc] = adapter.snapshot()["incidents"]
    assert inc["rule_id"] == "ML_ANOMALY"
    assert inc["detection_source"] == "ML model"
    # most abnormal feature first (by deviation from normal, not by raw value)
    assert inc["evidence"]["logs"] == ["gps_ekf_div_m = 120.0  (deviation from normal: +23.00)",
                                       "eph = 9.0  (deviation from normal: +0.50)"]


def test_rule_incidents_have_source_and_no_feature_logs(tmp_path, config, feed_dir):
    pipe = Pipeline(config)
    (feed_dir / "telemetry_feed_1.jsonl").write_text(json.dumps(telemetry_record(1.0)) + "\n")
    (feed_dir / "alerts_1.jsonl").write_text(json.dumps({
        "alert_id": "M1-1", "timestamp": 1_800_000_001.0, "state": "TRIGGERED", "rule_id": "M1_COURSE_DEVIATION",
        "rule_name": "Course deviation", "severity": "WARNING", "description": "off course"}) + "\n")
    pipe.step()
    [inc] = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl")).snapshot()["incidents"]
    assert inc["detection_source"] == "Course monitor (M1-M4)"
    assert inc["evidence"]["logs"] == []


# -- the real model on the real recordings ------------------------------------------
def _real_ml():
    pytest.importorskip("sklearn")
    if not NORMAL_CSV.is_file():
        pytest.skip("vendored normal flight not available")
    ml = MLAdapter("knn", (NORMAL_CSV,))
    assert ml.loaded, ml.error
    return ml


def _replay(tmp_path, scenario, ml):
    feed = tmp_path / scenario
    shutil.copytree(DEMO / scenario / "logs", feed)
    pipe = Pipeline(BackendConfig(feed_dir=feed, pipeline=PipelineConfig()), ml=ml)
    while pipe.step():
        pass
    return pipe


def test_real_model_trains_and_reports_status():
    ml = _real_ml()
    st = ml.status()
    assert st["trained"]["method"] == "knn" and st["trained"]["frames"] > 200
    assert st["normal_csvs"] == ["normal_flight_01.csv"]


def test_real_model_silent_on_normal_flight(tmp_path):
    pipe = _replay(tmp_path, "normal", _real_ml())
    assert [a for a in pipe.store.alerts() if a.get("rule_id") == "ML_ANOMALY"] == []


@pytest.mark.parametrize("scenario", ["sc01_step_jump", "sc01b_slow_drift", "sc02_gps_degradation"])
def test_real_model_detects_attacks(tmp_path, scenario):
    pipe = _replay(tmp_path, scenario, _real_ml())
    ml_alerts = [a for a in pipe.store.alerts() if a.get("rule_id") == "ML_ANOMALY"]
    assert ml_alerts, f"ML raised no alert on {scenario}"
    incidents = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl")).snapshot()["incidents"]
    ml_inc = [i for i in incidents if i["rule_id"] == "ML_ANOMALY"]
    assert len(ml_inc) == 1 and ml_inc[0]["detection_source"] == "ML model"
    assert ml_inc[0]["location"] is not None
    assert "deviation from normal" in ml_inc[0]["evidence"]["logs"][0]
