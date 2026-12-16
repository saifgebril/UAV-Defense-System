"""Regression tests for the Dec 2026 detector fixes.

V-1..V-4: Saif's SITL handover (02_for_yassin_detector.md, 16 Dec 2026).
D-01..D-05: FULL_CODE_AUDIT.md. CLK: VM clock stepped back mid-flight (tf01 recording).
Each test reproduces a reported failure (written against willix_7 d8760c7 behaviour).
"""
import math
import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from detection import AnomalyDetector, InvalidFrameError  # noqa: E402

LAT0, LON0 = -35.3632622, 149.1652374
M_PER_DEG = 111139.0


def frame(t, north_m=0.0, **kw):
    """One flat feed record, flying north. Keyword args override/add fields; None = null."""
    lat = LAT0 + north_m / M_PER_DEG
    row = {
        "relative_time_sec": t, "flight_mode": "AUTO", "is_armed": 1,
        "lat": lat, "lon": LON0, "raw_lat": lat, "raw_lon": LON0,
        "alt_relative": 60.0, "airspeed": 22.0, "groundspeed_fused": 22.0,
        "gps_fix_type": 3, "satellites_visible": 10, "eph": 1.0,
    }
    row.update(kw)
    return row


def fly(det, t0, t1, dt=0.2, v=22.0, north0=0.0, **kw):
    """Straight flight north at v m/s; returns (alerts, t_end, north_end)."""
    out, t, n = [], t0, north0
    while t < t1 - 1e-9:
        out += det.process_frame(frame(t, n, **kw))
        t = round(t + dt, 4)
        n += v * dt
    return out, t, n


def opened(alerts, rule=None):
    return [a for a in alerts if a.state == "TRIGGERED" and (rule is None or a.rule_id == rule)]


# ---------------------------------------------------------------- V-2 take-off cold start
def test_v2_no_flight_rules_in_first_seconds_after_takeoff():
    det = AnomalyDetector("plane")
    # ground station up for 60 s before take-off (start-up cold start long over)
    fly(det, 0.0, 60.0, v=0.0, alt_relative=0.0, is_armed=0, airspeed=0.0, groundspeed_fused=0.0)
    # take-off, and a GPS step 3 s later (the kind of climb artefact Saif saw)
    a1, t, n = fly(det, 60.0, 63.0)
    a2 = det.process_frame(frame(t, n + 150.0))
    assert not opened(a1 + a2, "R1_KINEMATIC")


def test_v2_flight_rules_run_after_settle():
    det = AnomalyDetector("plane")
    fly(det, 0.0, 60.0, v=0.0, alt_relative=0.0, is_armed=0, airspeed=0.0, groundspeed_fused=0.0)
    _, t, n = fly(det, 60.0, 72.0)                      # 12 s airborne > 10 s settle
    out = det.process_frame(frame(t, n + 150.0))
    assert opened(out, "R1_KINEMATIC")


def test_v2_landing_resolves_open_flight_alert():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 25.0)
    assert opened(det.process_frame(frame(t, n + 150.0)), "R1_KINEMATIC")
    out = det.process_frame(frame(t + 0.2, n + 150.0, alt_relative=0.0))
    assert any(a.rule_id == "R1_KINEMATIC" and a.state == "RESOLVED" for a in out)


# ---------------------------------------------------------------- clock step
def test_clock_step_backwards_is_not_a_gps_jump():
    det = AnomalyDetector("plane")
    a1, t, n = fly(det, 0.0, 60.0)
    # time base jumps back 1.4 s (NTP), aircraft keeps flying normally
    a2, _, _ = fly(det, t - 1.4, t + 20.0, north0=n)
    assert not opened(a1 + a2)
    assert det.input_issues["time_backwards"] == 1


# ---------------------------------------------------------------- R1 sample skips (V-3 part)
def test_r1_skipped_gps_sample_is_not_a_jump():
    det = AnomalyDetector("plane")
    v = 26.0
    _, t, n = fly(det, 0.0, 30.0, v=v, groundspeed_fused=v)
    out = []
    for _ in range(20):   # every 3rd frame repeats the previous raw position, the next jumps 2 steps
        for k in range(3):
            n += v * 0.2
            raw_n = n - v * 0.2 if k == 1 else n
            out += det.process_frame(frame(t, n, groundspeed_fused=v, raw_lat=LAT0 + raw_n / M_PER_DEG))
            t = round(t + 0.2, 4)
    assert not opened(out, "R1_KINEMATIC")


def test_r1_uses_gps_sample_time_when_available():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    # two GPS samples 0.2 s apart (receiver clock) arrive only 0.05+ s apart: not a jump
    out = det.process_frame(frame(t, n + 4.4, raw_gps_time_s=100.0))
    out += det.process_frame(frame(t + 0.06, n + 8.8, raw_gps_time_s=100.2))
    assert not opened(out, "R1_KINEMATIC")


# ---------------------------------------------------------------- V-1 R2 wind
def _windy(det, t0, t1, wind_n, wind_e, airspeed=22.0, heading_deg=0.0, n0=0.0):
    """Flying with the given air velocity; ground velocity = air + wind."""
    h = math.radians(heading_deg)
    vn, ve = airspeed * math.cos(h) + wind_n, airspeed * math.sin(h) + wind_e
    out, t, n = [], t0, n0
    while t < t1 - 1e-9:
        out += det.process_frame(frame(t, n, airspeed=airspeed, groundspeed_fused=math.hypot(vn, ve),
                                       vx=vn, vy=ve, heading=heading_deg))
        t = round(t + 0.2, 4)
        n += vn * 0.2
    return out, t, n


def test_v1_steady_12mps_headwind_does_not_trip_r2():
    det = AnomalyDetector("plane")
    out, _, _ = _windy(det, 0.0, 120.0, wind_n=-12.0, wind_e=0.0)   # groundspeed 10, airspeed 22
    assert not opened(out, "R2_SPEED_DELTA")


def test_v1_sudden_airspeed_loss_still_trips_r2():
    det = AnomalyDetector("plane")
    _, t, n = _windy(det, 0.0, 60.0, wind_n=-6.0, wind_e=0.0)
    # pitot failure: airspeed reads 4 m/s, real motion unchanged (ground velocity 16 m/s north)
    out = []
    for _ in range(15):
        out += det.process_frame(frame(t, n, airspeed=4.0, groundspeed_fused=16.0, vx=16.0, vy=0.0, heading=0.0))
        t = round(t + 0.2, 4); n += 16.0 * 0.2
    assert opened(out, "R2_SPEED_DELTA")


def test_r2_falls_back_to_scalar_without_heading():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, _, _ = fly(det, t, t + 5.0, north0=n, groundspeed_fused=5.0)   # no vx/vy/heading
    assert opened(out, "R2_SPEED_DELTA")


# ---------------------------------------------------------------- R6 turn (V-3 part)
def test_r6_tight_turn_with_ekf_velocity_no_alarm():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0, vx=22.0, vy=0.0)
    r, v, out = 80.0, 22.0, []
    cn, ce = n, r                                     # turn centre
    for i in range(int(60 / 0.2)):                    # 60 s of 80 m radius turn
        ang = -math.pi / 2 + v / r * (i * 0.2)       # starts at the aircraft, heading north
        pn, pe = cn + r * math.cos(ang), ce + r * math.sin(ang)
        vn, ve = -v * math.sin(ang), v * math.cos(ang)
        lat, lon = LAT0 + pn / M_PER_DEG, LON0 + pe / (M_PER_DEG * math.cos(math.radians(LAT0)))
        out += det.process_frame(frame(t, lat=lat, lon=lon, raw_lat=lat, raw_lon=lon, vx=vn, vy=ve))
        t = round(t + 0.2, 4)
    assert not opened(out, "R6_DRIFT")


# ---------------------------------------------------------------- D-01..D-05 / V-4
def test_d01_null_position_does_not_blind_r3():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out = []
    for i in range(10):
        out += det.process_frame(frame(t + 0.2 * i, n, raw_lat=None, raw_lon=None))   # must not raise
    assert opened(out, "R3_GPS_HEALTH")
    assert not opened(out, "R5_GPS_EKF_DIV") and not opened(out, "R1_KINEMATIC")


def test_d02_unknown_gps_health_is_not_healthy():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, _, _ = fly(det, t, t + 3.0, north0=n, gps_fix_type=None, satellites_visible=None, eph=None)
    assert opened(out, "R3_GPS_HEALTH")


def test_d02_known_255_sentinel_with_good_fix_still_quiet():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, _, _ = fly(det, t, t + 3.0, north0=n, satellites_visible=255, eph=655.35)
    assert not opened(out, "R3_GPS_HEALTH")


def test_d03_zero_zero_raw_position_is_no_fix_not_spoofing():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, _, _ = fly(det, t, t + 10.0, north0=n, raw_lat=0.0, raw_lon=0.0, gps_fix_type=1, satellites_visible=0)
    spoof = [a for a in opened(out) if a.rule_id in ("R1_KINEMATIC", "R5_GPS_EKF_DIV", "R6_DRIFT")]
    assert not spoof and opened(out, "R3_GPS_HEALTH")


def test_d04_v4_stale_gps_dropout_is_not_spoofing():
    """Audit repro audit4: raw GPS freezes at t=12 s while the fused position moves on."""
    det = AnomalyDetector("plane")
    out = []
    for i in range(160):
        t = i * 0.25
        n = t * 22.0
        frozen = t >= 25.0
        raw_n = 25.0 * 22.0 if frozen else n
        out += det.process_frame(frame(t, n, raw_lat=LAT0 + raw_n / M_PER_DEG, vx=22.0, vy=0.0,
                                       raw_gps_age_s=(t - 25.0) if frozen else 0.05))
    spoof = [a for a in opened(out) if a.rule_id in ("R1_KINEMATIC", "R5_GPS_EKF_DIV", "R6_DRIFT")]
    assert not spoof, [(a.rule_id, a.flight_time_s) for a in spoof]
    r3 = opened(out, "R3_GPS_HEALTH")
    assert r3 and "stale" in r3[0].description


def test_d05_nan_or_missing_time_is_a_reported_frame_error():
    det = AnomalyDetector("plane")
    for bad in (float("nan"), None, float("inf")):
        with pytest.raises(InvalidFrameError):
            det.process_frame(frame(bad))
    assert det.input_issues["invalid_time"] == 3


def test_string_nulls_from_csv_are_treated_as_missing():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    det.process_frame(frame(t, n, roll_deg="", pitch_deg="", vx="", vy=""))   # must not raise


# ---------------------------------------------------------------- SITL dataset (flight_tests)
def test_feed_gap_after_gps_outage_is_not_drift():
    """tf10: no-fix rows are dropped from the CSV, so a 15 s outage is a frame gap."""
    det = AnomalyDetector("plane")
    a1, t, n = fly(det, 0.0, 60.0, vx=22.0, vy=0.0)
    # 15 s with no frames; the aircraft flew on (and the EKF position wandered 250 m off)
    a2, _, _ = fly(det, t + 15.0, t + 60.0, north0=n + 22.0 * 15.0 + 250.0, vx=22.0, vy=0.0)
    assert not opened(a1 + a2)
    assert det.input_issues["feed_gap"] == 1


def test_r7_gust_roll_overshoot_is_quiet_but_held_roll_alerts():
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, t, n = fly(det, t, t + 0.6, north0=n, roll_deg=68.0, pitch_deg=5.0)   # 3 frames: gust (tf02)
    out2, t, n = fly(det, t, t + 5.0, north0=n, roll_deg=10.0)
    assert not opened(out + out2, "R7_ATTITUDE")
    out3, _, _ = fly(det, t, t + 2.0, north0=n, roll_deg=78.0)
    assert opened(out3, "R7_ATTITUDE")


def test_r4_storm_climb_quiet_but_altitude_step_alerts():
    """tf11 (turbulence 4): real 1 s climbs of ~14 m/s with frame-to-frame noise up to 23 m/s."""
    det = AnomalyDetector("plane")
    _, t, n = fly(det, 0.0, 30.0)
    out, alt = [], 60.0
    for i in range(10):                        # 2 s of 14 m/s climb, +-0.5 m jitter per frame
        alt += 14.0 * 0.2
        out += det.process_frame(frame(t, n, alt_relative=alt + (0.5 if i % 2 else -0.5)))
        t = round(t + 0.2, 4); n += 4.4
    assert not opened(out, "R4_VERTICAL")
    out = []
    for _ in range(6):                         # altitude steps 40 m and stays: 40 m/s over 1 s
        out += det.process_frame(frame(t, n, alt_relative=alt + 40.0))
        t = round(t + 0.2, 4); n += 4.4
    assert opened(out, "R4_VERTICAL")
