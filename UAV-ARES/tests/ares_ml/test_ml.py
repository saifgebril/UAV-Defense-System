"""Tests for src/ares_ml. Synthetic flights, so they need no data files (one test uses the vendored CSV if present)."""
import math
import re
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")

from ares_ml import FEATURES, FeatureExtractor, MLDetector, train_model
from ares_ml.model import METHODS

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "vendor" / "ares_anomaly_detector" / "data" / "processed" / "normal_flight_01.csv"


def flight(seconds=200.0, dt=0.25, speed=22.0, jump_at=None, jump_m=0.0, sats_drop_at=None):
    """Straight-ish flight east at `speed`, armed and airborne after 12 s. Optional GPS jump / satellite drop."""
    rows, lat0, lon0 = [], -35.3632, 149.1652
    m_per_deg_lon = 111320 * math.cos(math.radians(lat0))
    t, x = 0.0, 0.0
    while t <= seconds:
        x += speed * dt if t > 12 else 0.0
        wobble = 1.5 * math.sin(t / 7.0)
        lon = lon0 + x / m_per_deg_lon
        lat = lat0 + wobble / 111320
        rlat, rlon = lat + 3 / 111320, lon
        if jump_at is not None and jump_at <= t <= jump_at + 15:
            rlon += jump_m / m_per_deg_lon
        sats = 3 if (sats_drop_at is not None and sats_drop_at <= t <= sats_drop_at + 10) else 10
        rows.append({"relative_time_sec": f"{t:.2f}", "lat": lat, "lon": lon, "raw_lat": rlat, "raw_lon": rlon,
                     "groundspeed_fused": speed if t > 12 else 0.0, "groundspeed_hud": speed if t > 12 else 0.0,
                     "airspeed": (speed + 0.5) if t > 12 else 0.0, "alt_relative": 80 if t > 12 else 0.1,
                     "alt_msl": 664.0, "raw_alt": 664.5, "eph": 1.2, "satellites_visible": sats,
                     "gps_fix_type": 3, "is_armed": "True" if t > 10 else "False", "flight_mode": "AUTO"})
        t += dt
    return rows


def train_on(rows, method="knn"):
    fx = FeatureExtractor()
    X = [f["x"] for f in map(fx.update, rows) if f and f["airborne"]]
    return train_model(np.asarray(X), method=method)


def triggers(det, rows):
    return [a["flight_time_s"] for r in rows for a in det.process_frame(r) if a["state"] == "TRIGGERED"]


def test_feature_vector_shape_and_missing_fields():
    fx = FeatureExtractor()
    assert fx.update({"relative_time_sec": "1"}) is None          # no position -> unusable, no crash
    f = fx.update(flight(1)[0])
    assert len(f["x"]) == len(FEATURES) and not f["airborne"]


def test_acceleration_is_not_drift():
    """Takeoff acceleration must not look like drift (regression: compare with window-mean groundspeed)."""
    fx = FeatureExtractor(cold_start_s=0, min_airborne_alt_m=-1)
    rows, v = [], 0.0
    for i in range(80):
        t = i * 0.25
        v = min(22.0, v + 2.0 * 0.25)
        x = sum(min(22.0, 2.0 * 0.25 * (k + 1)) * 0.25 for k in range(i))
        lon = 149.1652 + x / (111320 * math.cos(math.radians(-35.3632)))
        rows.append({"relative_time_sec": t, "lat": -35.3632, "lon": lon, "raw_lat": -35.3632, "raw_lon": lon,
                     "groundspeed_fused": v, "is_armed": 1, "alt_relative": 50})
    chord = [f["x"][FEATURES.index("chord_minus_gs")] for f in map(fx.update, rows) if f]
    assert max(chord) < 2.0


@pytest.mark.parametrize("method", ["knn", "lof"])
def test_normal_flight_quiet_and_jump_detected(method):
    b = train_on(flight(), method)
    assert triggers(MLDetector(b), flight()) == []
    hits = triggers(MLDetector(b), flight(jump_at=100, jump_m=130))
    assert hits and 100 <= hits[0] <= 103


def test_satellite_drop_detected_although_constant_in_training():
    b = train_on(flight())
    hits = triggers(MLDetector(b), flight(sats_drop_at=100))
    assert hits and 100 <= hits[0] <= 102


def test_alert_shape_matches_rule_alerts():
    det = MLDetector(train_on(flight()))
    al = [a for r in flight(jump_at=100, jump_m=130) for a in det.process_frame(r)]
    states = [a["state"] for a in al]
    assert states[0] == "TRIGGERED" and "RESOLVED" in states
    for k in ("alert_id", "rule_id", "severity", "confidence", "description", "metrics", "flight_time_s", "source"):
        assert k in al[0]
    assert len({a["alert_id"] for a in al}) == 1 and al[0]["source"] == "ares_ml"
    assert "consistent with" in al[0]["description"].lower()


def test_bad_method_rejected():
    with pytest.raises(ValueError):
        train_model(np.zeros((10, len(FEATURES))), method="magic")
    assert set(METHODS) == {"knn", "lof", "iforest"}


def test_package_is_read_only():
    """NFR-05: the ML package must never send anything to an aircraft."""
    src = "\n".join(p.read_text() for p in (ROOT / "src" / "ares_ml").glob("*.py"))
    assert not re.search(r"pymavlink|mavutil|\.mav\.\w+_send|command_long|set_mode", src)


@pytest.mark.skipif(not CSV.exists(), reason="vendored normal flight not present")
def test_real_normal_flight_in_sample_quiet():
    from ares_ml.model import detector_from_csv
    from ares_ml.train import read_csv
    assert triggers(detector_from_csv(str(CSV)), read_csv(CSV)) == []
