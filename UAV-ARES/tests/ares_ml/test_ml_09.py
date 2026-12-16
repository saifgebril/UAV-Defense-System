"""Branch 09: ML fixes from the external review triage (GPT-21/22/23/24/25)."""
import numpy as np
import pytest

pytest.importorskip("sklearn")

from ares_ml import FeatureExtractor, MLDetector, train_model  # noqa: E402
from test_ml import flight, train_on  # noqa: E402


def test_cold_start_counts_from_takeoff_not_from_process_start():
    fx = FeatureExtractor()
    first = next(f["t"] for f in map(fx.update, flight(60)) if f and f["airborne"])
    assert first >= 22.0                                      # armed + above 5 m from t=12.25, plus 10 s


def test_cold_start_restarts_after_landing():
    fx = FeatureExtractor()
    rows = flight(120)
    for r in rows:
        if 50 <= float(r["relative_time_sec"]) < 60:
            r["alt_relative"] = 0.1
    out = {float(r["relative_time_sec"]): fx.update(r) for r in rows}
    assert out[49.0]["airborne"] and not out[55.0]["airborne"]
    assert not out[65.0]["airborne"] and out[75.0]["airborne"]


def test_duplicate_and_backward_timestamps_are_ignored():
    fx = FeatureExtractor()
    rows = flight(5)
    assert fx.update(rows[10]) is not None
    assert fx.update(rows[10]) is None
    assert fx.update(rows[5]) is None
    assert len(fx._win) == 1
    assert fx.update(rows[11]) is not None


def test_degenerate_training_data_is_rejected():
    with pytest.raises(ValueError):
        train_model(np.zeros((60, 8)))


def test_open_ml_alert_is_resolved_when_the_aircraft_lands():
    det = MLDetector(train_on(flight()))
    alerts = []
    for r in flight(112, jump_at=100, jump_m=130):
        alerts += det.process_frame(r)
    assert any(a["state"] == "TRIGGERED" for a in alerts) and det._open
    last = flight(112)[-1]
    landed = dict(last, relative_time_sec="113.0", alt_relative=0.1)
    out = det.process_frame(landed)
    assert [a["state"] for a in out] == ["RESOLVED"]
    assert "no longer airborne" in out[0]["description"]
    assert det._open is None and det._bad == 0 and det._good == 0
    assert det.process_frame(dict(landed, relative_time_sec="114.0")) == []