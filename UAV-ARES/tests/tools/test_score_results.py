"""Tests for tools/score_results.py.

Correctness check: on the three synthetic scenarios the delays must equal `python -m ares_ml.evaluate`
(rules 0.00 / 10.74 / 0.50 s, kNN 0.50 / 7.74 / 0.50 s). Run from UAV-ARES/:

    PYTHONPATH=src python -m pytest tests/tools -q
"""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("sklearn")

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "vendor" / "ares_anomaly_detector" / "data" / "processed"
TRUTH = ROOT / "tools" / "truth" / "synthetic"

_spec = importlib.util.spec_from_file_location("score_results", ROOT / "tools" / "score_results.py")
sr = importlib.util.module_from_spec(_spec)
sys.modules["score_results"] = sr
_spec.loader.exec_module(sr)

needs_data = pytest.mark.skipif(not (DATA / "normal_flight_01.csv").is_file(), reason="vendored CSVs missing")

# recording -> (rules delay, kNN delay), from `PYTHONPATH=src python -m ares_ml.evaluate`
EXPECTED = {
    "attack_flight_sc01": (0.00, 0.50),
    "attack_flight_sc01b_drift": (10.74, 7.74),
    "attack_flight_sc02_health": (0.50, 0.50),
}


@pytest.fixture(scope="module")
def synthetic_scores(tmp_path_factory):
    flights = sr.load_flights(TRUTH, tmp_path_factory.mktemp("conv"))
    return {s.flight.name: s for s in sr.score_flights(flights, method="knn")}


def _delay(score, det):
    hit = det.first[0]
    assert hit is not None, f"{score.flight.name}: missed"
    return hit[0] - score.flight.attacks[0].start_s


@needs_data
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_delays_match_ares_ml_evaluate(synthetic_scores, name):
    s = synthetic_scores[name]
    rules, knn = EXPECTED[name]
    assert _delay(s, s.rules) == pytest.approx(rules, abs=0.005)
    assert s.ml is not None
    assert _delay(s, s.ml) == pytest.approx(knn, abs=0.005)
    assert s.rules.false == [] and s.ml.false == []          # evaluate.py: 0 before / 0 after on all three


@needs_data
def test_rule_delays_equal_evaluate_functions(synthetic_scores):
    """Same numbers when computed by ares_ml.evaluate itself (guards against the hard-coded table going stale)."""
    from ares_ml import evaluate
    from ares_ml.train import read_csv
    for _, fn in evaluate.SCENARIOS:
        rows = read_csv(DATA / fn)
        win = evaluate.window(rows)
        trig, _ = evaluate.run_rules(sr.DEFAULT_DETECTOR_SRC, rows)
        ref = evaluate.summarize(trig, win, 0.0)
        s = synthetic_scores[Path(fn).stem]
        assert s.flight.windows()[0] == pytest.approx(win)
        assert _delay(s, s.rules) == pytest.approx(ref["ttd"], abs=1e-9)


@needs_data
def test_synthetic_set_is_marked_fallback_and_normal_flight_not_ml_scored(synthetic_scores):
    for name in EXPECTED:
        assert synthetic_scores[name].training.fallback
        assert synthetic_scores[name].training.flights == ["normal_flight_01"]
    normal = synthetic_scores["normal_flight_01"]
    assert normal.ml is None and normal.training.frames is None
    assert normal.rules.false == []
    assert 200 < normal.airborne_s < 230                     # evaluate.py's blocked CV covers 212 s


@needs_data
def test_leave_one_flight_out_with_two_normal_flights(tmp_path):
    """With a second normal flight, nobody is trained on itself, on an attack flight, or on its own source."""
    for name in ("normal_flight_01", "attack_flight_sc01"):
        shutil.copy(DATA / f"{name}.csv", tmp_path / f"{name}.csv")
    shutil.copy(DATA / "normal_flight_01.csv", tmp_path / "normal_copy.csv")
    (tmp_path / "normal_flight_01.truth.json").write_text(json.dumps({"recording": "normal_flight_01", "attacks": []}))
    (tmp_path / "normal_copy.truth.json").write_text(json.dumps({"recording": "normal_copy", "attacks": []}))
    (tmp_path / "attack_flight_sc01.truth.json").write_text(json.dumps({
        "recording": "attack_flight_sc01", "derived_from": "normal_flight_01",
        "attacks": [{"type": "jump", "start_s": 140.09, "end_s": 155.09, "time_ref": "log_start"}]}))
    flights = {f.name: f for f in sr.load_flights(tmp_path, tmp_path / "conv")}
    allf = list(flights.values())
    assert sr.ml_training(flights["normal_flight_01"], allf, False).flights == ["normal_copy"]
    assert sr.ml_training(flights["normal_copy"], allf, False).flights == ["normal_flight_01"]
    plan = sr.ml_training(flights["attack_flight_sc01"], allf, False)
    assert plan.flights == ["normal_copy"] and not plan.fallback
    # Strict mode never falls back to the source flight.
    alone = [flights["normal_flight_01"], flights["attack_flight_sc01"]]
    assert sr.ml_training(flights["attack_flight_sc01"], alone, True).frames is None
    assert sr.ml_training(flights["attack_flight_sc01"], alone, False).fallback


def test_first_alert_and_false_alarm_definitions():
    O = sr.Opened
    opened = [O(10.0, "R5"), O(100.0, "R1"), O(100.0, "R5"), O(112.9, "R6"), O(113.1, "R6"), O(200.0, "R3")]
    assert sr.first_in(opened, 100.0, 110.0) == (100.0, "R1+R5")
    assert sr.first_in(opened, 150.0, 160.0) is None                               # missed
    # window 100-110 + 3 s grace: 112.9 belongs to the attack, 113.1 does not
    assert [o.t for o in sr.false_alarms(opened, [(100.0, 110.0)])] == [10.0, 113.1, 200.0]
    assert [o.t for o in sr.false_alarms(opened, [])] == [o.t for o in opened]


def test_airborne_seconds_counts_only_armed_and_above_5_m():
    rows = [{"relative_time_sec": t, "is_armed": armed, "alt_relative": alt} for t, armed, alt in [
        (0, "False", 0), (1, "True", 0), (2, "True", 6), (3, "True", 10), (4, "True", 10), (20, "True", 10), (21, "True", 3)]]
    assert sr.airborne_seconds(rows) == pytest.approx(2.0)   # 2-3, 3-4; the 16 s gap and the drop below 5 m do not count


def test_truth_file_rejects_unknown_time_ref(tmp_path):
    (tmp_path / "x.csv").write_text("relative_time_sec,is_armed,alt_relative\n0,False,0\n")
    (tmp_path / "x.truth.json").write_text(json.dumps(
        {"recording": "x", "attacks": [{"type": "jump", "start_s": 1, "end_s": 2, "time_ref": "arm"}]}))
    with pytest.raises(ValueError, match="time_ref"):
        sr.load_flights(tmp_path, tmp_path / "conv")


@needs_data
def test_main_writes_csv_and_markdown(tmp_path, capsys):
    assert sr.main(["--out", str(tmp_path)]) == 0
    md = (tmp_path / "scores.md").read_text(encoding="utf-8")
    assert "| attack_flight_sc01b_drift | drift | 140.09 s | 150.83 s (R6_DRIFT) | 10.74 s | 147.83 s | 7.74 s |" in md
    lines = (tmp_path / "scores.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("Flight,Attack,Starts") and len(lines) == 5
    assert "RULES vs ML (knn)" in capsys.readouterr().out
