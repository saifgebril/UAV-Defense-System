"""Real roll/pitch/baro in the feed leave no input gap; backend ML status shows the shared model."""
from __future__ import annotations

import hashlib

import pytest

from ares_backend.adapters import DetectorAdapter, MLAdapter
from ares_backend.config import build_config
from ares_backend.pipeline import Pipeline
from conftest import ROOT, StubDetector, StubImpact, telemetry_record


class Quiet:
    def process_frame(self, record):
        return []


def test_no_input_gap_when_roll_pitch_and_baro_are_present():
    adapter = DetectorAdapter(None, factory=lambda v: Quiet())
    adapter.process(telemetry_record(0.0, roll_deg=1.0, pitch_deg=2.0, baro_alt=100.0))
    assert adapter.input_gaps() == []
    adapter.process(telemetry_record(1.0, roll_deg=None, pitch_deg=None, baro_alt=None))
    assert len(adapter.input_gaps()) == 2


def _model(tmp_path, n=300):
    pytest.importorskip("sklearn")
    pytest.importorskip("joblib")
    import numpy as np
    from ares_ml.model import save_model, train_model
    f = tmp_path / "shared.joblib"
    save_model(train_model(np.random.default_rng(1).normal(size=(n, 8))), str(f))
    return f


def test_backend_loads_the_model_file_and_reports_source_and_sha(tmp_path, config):
    f = _model(tmp_path)
    cfg = build_config({"feed_dir": str(config.feed_dir), "ml": {"enabled": True, "model_file": str(f)}}, tmp_path)
    pipe = Pipeline(cfg, detector=StubDetector(), impact=StubImpact())
    ml = pipe.status()["ml"]
    assert ml["loaded"] is True
    assert ml["model"] == {"source": "file", "n_train": 300, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()[:12]}


def test_csv_trained_model_reports_source_csv():
    pytest.importorskip("sklearn")
    csv = ROOT / "vendor" / "ares_anomaly_detector" / "data" / "processed" / "normal_flight_01.csv"
    status = MLAdapter(normal_csvs=(csv,)).status()
    assert status["loaded"] and status["model"]["source"] == "csv" and status["model"]["sha256"] is None
    assert status["model"]["n_train"] > 200


def test_missing_model_file_is_reported_not_fatal(tmp_path):
    status = MLAdapter(model_file=tmp_path / "nope.joblib").status()
    assert status["loaded"] is False and "not found" in status["error"] and status["model"]["sha256"] is None


def test_shipped_backend_config_uses_the_shared_model_file():
    from ares_backend.config import load_config
    cfg = load_config(ROOT / "configs" / "backend.yaml")
    assert cfg.ml.enabled and cfg.ml.model_file == (ROOT / "models" / "ares_ml.joblib").resolve()