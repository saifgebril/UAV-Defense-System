import csv
import math
import sys
from pathlib import Path
import pytest

MODULE_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = MODULE_DIR / "src"
DATA_DIR = MODULE_DIR / "data" / "processed"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from alert_generator import AlertManager, AlertSeverity, AlertState
from detection import AnomalyDetector, SchemaAdapter, load_thresholds


def make_frame(
    t: float,
    raw_lat: float = -35.3632622,
    raw_lon: float = 149.1652374,
    fused_lat: float | None = None,
    fused_lon: float | None = None,
    alt_rel: float = 50.0,
    is_armed: str = "True",
    flight_mode: str = "CIRCLE",
    airspeed: float = 22.0,
    groundspeed: float = 22.0,
    fix_type: int = 3,
    satellites: int = 10,
    eph: float = 1.1,
    vx: float | None = None,
    vy: float | None = None,
):
    row = {
        "relative_time_sec": str(t),
        "flight_mode": flight_mode,
        "is_armed": is_armed,
        "lat": str(raw_lat if fused_lat is None else fused_lat),
        "lon": str(raw_lon if fused_lon is None else fused_lon),
        "alt_relative": str(alt_rel),
        "airspeed": str(airspeed),
        "groundspeed_fused": str(groundspeed),
        "raw_lat": str(raw_lat),
        "raw_lon": str(raw_lon),
        "gps_fix_type": str(fix_type),
        "satellites_visible": str(satellites),
        "eph": str(eph),
    }
    # EKF velocity (north, east). Only written when provided so existing tests
    # keep their vx=vy=0 default behaviour.
    if vx is not None:
        row["vx"] = str(vx)
    if vy is not None:
        row["vy"] = str(vy)
    return row


def warm_up_detector(det: AnomalyDetector, start_t: float = 0.0, end_t: float = 22.0, dt: float = 0.25):
    lat = -35.3632622
    t = start_t
    while t <= end_t:
        lat += (22.0 * dt) / 111139.0
        det.process_frame(make_frame(t=t, raw_lat=lat))
        t += dt
    return t, lat


def test_load_thresholds_plane_and_missing():
    cfg = load_thresholds("plane")
    for key in ("guards", "R1_KINEMATIC", "R2_SPEED_DELTA", "R3_GPS_HEALTH", "R5_GPS_EKF_DIV", "R6_DRIFT"):
        assert key in cfg
    with pytest.raises(FileNotFoundError):
        load_thresholds("nonexistent_vehicle")


def test_schema_adapter_aliases_and_missing_mandatory():
    row_alt = {
        "timestamp_s": "12.5",
        "gps_lat": "-35.36",
        "gps_lon": "149.16",
        "lat": "-35.36",
        "lon": "149.16",
        "groundspeed": "21.5",
    }
    assert SchemaAdapter.extract_float(row_alt, "time") == 12.5
    assert SchemaAdapter.extract_float(row_alt, "raw_lat") == -35.36
    assert SchemaAdapter.extract_float(row_alt, "groundspeed") == 21.5
    with pytest.raises(KeyError):
        SchemaAdapter.extract_float({"timestamp_s": "1.0"}, "raw_lat")


def test_guards_cold_start_and_ground_suppression():
    det = AnomalyDetector("plane")
    alerts = []
    for i in range(10):
        lat = -35.36 + (i * 0.01 if i == 5 else 0.0)
        alerts.extend(det.process_frame(make_frame(t=float(i), raw_lat=lat, fix_type=1, satellites=2)))
    assert alerts == []

    det2 = AnomalyDetector("plane")
    t, lat = warm_up_detector(det2)
    for k in range(5):
        assert det2.process_frame(make_frame(t=t + k * 0.25, raw_lat=lat, is_armed="False", fix_type=1, satellites=2)) == []

    det3 = AnomalyDetector("plane")
    t, lat = warm_up_detector(det3)
    seen_rules = set()
    for k in range(8):
        out = det3.process_frame(
            make_frame(t=t + k * 0.25, raw_lat=lat, alt_rel=1.0, is_armed="True", airspeed=45.0, groundspeed=22.0, fix_type=1, satellites=3, eph=5.5)
        )
        seen_rules.update(a.rule_id for a in out)
    assert "R3_GPS_HEALTH" in seen_rules
    assert "R2_SPEED_DELTA" not in seen_rules


def test_r1_kinematic_tripwire():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    out = det.process_frame(make_frame(t=t, raw_lat=lat + 120.0 / 111139.0, fused_lat=lat))
    r1 = [a for a in out if a.rule_id == "R1_KINEMATIC"]
    assert len(r1) == 1 and r1[0].state == "TRIGGERED" and r1[0].severity == "CRITICAL"


def test_r2_speed_delta_triggers_after_persistence():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    triggered = []
    for k in range(8):
        lat += (22.0 * 0.25) / 111139.0
        out = det.process_frame(make_frame(t=t + k * 0.25, raw_lat=lat, airspeed=35.0, groundspeed=22.0))
        triggered.extend(a for a in out if a.rule_id == "R2_SPEED_DELTA")
    assert any(a.state == "TRIGGERED" for a in triggered)


def test_r3_gps_health_trigger_and_resolution():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    events = []
    for k in range(5):
        lat += (22.0 * 0.25) / 111139.0
        events.extend(det.process_frame(make_frame(t=t + k * 0.25, raw_lat=lat, fix_type=1, satellites=3, eph=5.5)))
    assert any(a.rule_id == "R3_GPS_HEALTH" and a.state == "TRIGGERED" for a in events)

    t_res = t + 5 * 0.25
    resolved = []
    for k in range(8):
        lat += (22.0 * 0.25) / 111139.0
        resolved.extend(det.process_frame(make_frame(t=t_res + k * 0.25, raw_lat=lat, fix_type=3, satellites=10, eph=1.0)))
    assert any(a.rule_id == "R3_GPS_HEALTH" and a.state == "RESOLVED" for a in resolved)


def test_r5_gps_ekf_divergence():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    events = []
    for k in range(5):
        lat += (22.0 * 0.25) / 111139.0
        events.extend(det.process_frame(make_frame(t=t + k * 0.25, raw_lat=lat + 40.0 / 111139.0, fused_lat=lat)))
    assert any(a.rule_id == "R5_GPS_EKF_DIV" and a.state == "TRIGGERED" for a in events)


def test_r6_drift_slow_ramp_detection():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    events = []
    for k in range(40):
        lat += (29.0 * 0.25) / 111139.0
        events.extend(det.process_frame(make_frame(t=t + k * 0.25, raw_lat=lat, groundspeed=22.0, airspeed=22.0)))
    assert any(a.rule_id == "R6_DRIFT" and a.state == "TRIGGERED" for a in events)


def test_alert_manager_lifecycle_and_schema():
    mgr = AlertManager(heartbeat_interval_s=3.0)
    ctx = {"flight_mode": "CIRCLE", "is_armed": 1, "lat": -35.36, "lon": 149.16, "alt_rel_m": 50.0, "groundspeed_mps": 22.0}
    a1 = mgr.process_violation("R3_GPS_HEALTH", "GPS_Health", AlertSeverity.WARNING, 0.9, "Degraded", 5.5, 3.0, "m", 3, 100.0, ctx)
    assert a1 is not None and a1.state == AlertState.TRIGGERED.value
    assert {"alert_id", "timestamp", "flight_time_s", "state", "rule_id", "rule_name", "severity", "confidence", "description", "telemetry_context", "metrics", "mitigation_hint"}.issubset(a1.to_dict().keys())
    assert mgr.process_violation("R3_GPS_HEALTH", "GPS_Health", AlertSeverity.WARNING, 0.9, "Degraded", 5.5, 3.0, "m", 4, 101.5, ctx) is None
    a2 = mgr.process_violation("R3_GPS_HEALTH", "GPS_Health", AlertSeverity.WARNING, 0.9, "Degraded", 5.5, 3.0, "m", 5, 103.1, ctx)
    assert a2 is not None and a2.state == AlertState.ACTIVE.value and a2.alert_id == a1.alert_id
    a3 = mgr.process_resolution("R3_GPS_HEALTH", 105.0, ctx, 1.0, 3.0, "m")
    assert a3 is not None and a3.state == AlertState.RESOLVED.value and a3.alert_id == a1.alert_id


def test_normal_flight_zero_false_alarms():
    csv_path = DATA_DIR / "normal_flight_01.csv"
    if not csv_path.exists():
        pytest.skip("normal_flight_01.csv not present")
    det = AnomalyDetector("plane")
    alerts = []
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            alerts.extend(det.process_frame(row))
    assert alerts == []


@pytest.mark.parametrize("csv_name,expected_rule", [
    ("attack_flight_sc01.csv", "R1_KINEMATIC"),
    ("attack_flight_sc01b_drift.csv", "R6_DRIFT"),
    ("attack_flight_sc02_health.csv", "R3_GPS_HEALTH"),
])
def test_real_scenario_detections(csv_name: str, expected_rule: str):
    csv_path = DATA_DIR / csv_name
    if not csv_path.exists():
        pytest.skip(f"{csv_name} not present")
    det = AnomalyDetector("plane")
    pre_attack_triggers, in_attack_rules = [], set()
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            t = SchemaAdapter.extract_float(row, "time")
            is_attack = int(row.get("is_attack", 0))
            for a in det.process_frame(row):
                if a.state == "TRIGGERED":
                    if is_attack == 1:
                        in_attack_rules.add(a.rule_id)
                    elif t < 140.0:
                        pre_attack_triggers.append(a)
    assert pre_attack_triggers == []
    assert expected_rule in in_attack_rules



def test_r3_sentinel_suppression():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    f = make_frame(t=t, raw_lat=lat, satellites=255, eph=655.35)
    alerts = det.process_frame(f)
    assert not any(a.rule_id == "R3_GPS_HEALTH" for a in alerts)


def test_r4_vertical_triggers():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    # raw_alt vs alt_msl disagreement > 25.0m (persistence 2)
    f1 = make_frame(t=t, raw_lat=lat)
    f1["raw_alt"] = "640.0"
    f1["alt_msl"] = "600.0"
    f2 = make_frame(t=t + 0.25, raw_lat=lat)
    f2["raw_alt"] = "640.0"
    f2["alt_msl"] = "600.0"
    a1 = det.process_frame(f1)
    a2 = det.process_frame(f2)
    assert any(a.rule_id == "R4_VERTICAL" and a.state == "TRIGGERED" for a in (a1 + a2))


def test_r7_attitude_breach():
    det = AnomalyDetector("plane")
    t, lat = warm_up_detector(det)
    # roll breach > 72.0 deg held for 5 frames (persistence 5; gusts reach 68 deg for 0.6 s)
    alerts = []
    for i in range(5):
        f = make_frame(t=t + 0.25 * i, raw_lat=lat)
        f["roll_deg"] = "76.0"
        alerts += det.process_frame(f)
    assert any(a.rule_id == "R7_ATTITUDE" and a.state == "TRIGGERED" for a in alerts)


# ---------------------------------------------------------------------------
# R6 held-offset latch (week-10 task 1): a GPS offset that is ramped and then
# HELD must keep R6 active until the offset is removed, and turning on its own
# must not raise it (the gap is computed as a vector vs the EKF velocity).
# ---------------------------------------------------------------------------
MPD_LAT = 111139.0
LAT0 = -35.3632622
LON0 = 149.1652374


def _fly_north_with_offset(det, offset_m=120.0, warm_s=22.0, ramp_s=15.0,
                           hold_s=50.0, clear_s=0.0, v=22.0, dt=0.25):
    """Fly due north at v m/s (vx=v, vy=0). After warm-up, ramp a GPS position
    offset 0 -> offset_m over ramp_s, hold it for hold_s, then (if clear_s > 0)
    return it to 0 over clear_s followed by a 10 s clean tail. Returns alerts."""
    emitted = []
    t = 0.0
    true_n = 0.0
    t_ramp_end = warm_s + ramp_s
    t_hold_end = t_ramp_end + hold_s
    t_clear_end = t_hold_end + clear_s
    end = t_clear_end + (10.0 if clear_s > 0.0 else 0.0)
    while t <= end + 1e-9:
        true_n += v * dt
        if t < warm_s:
            off = 0.0
        elif t < t_ramp_end:
            off = offset_m * (t - warm_s) / ramp_s
        elif t < t_hold_end:
            off = offset_m
        elif clear_s > 0.0 and t < t_clear_end:
            off = offset_m * (1.0 - (t - t_hold_end) / clear_s)
        else:
            off = offset_m if clear_s <= 0.0 else 0.0
        raw_lat = LAT0 + (true_n + off) / MPD_LAT
        emitted += det.process_frame(
            make_frame(t=t, raw_lat=raw_lat, fused_lat=raw_lat, alt_rel=50.0,
                       groundspeed=v, airspeed=v, vx=v, vy=0.0)
        )
        t += dt
    return emitted


def test_r6_held_offset_latches_through_hold():
    det = AnomalyDetector("plane")
    events = _fly_north_with_offset(det, offset_m=120.0, ramp_s=15.0, hold_s=50.0)
    r6 = [a for a in events if a.rule_id == "R6_DRIFT"]
    assert any(a.state == "TRIGGERED" for a in r6)
    # The spoof never ends -> R6 must never resolve and must stay ACTIVE at the end.
    assert all(a.state != "RESOLVED" for a in r6)
    assert r6[-1].state == "ACTIVE"


def test_r6_held_offset_resolves_after_spoof_cleared():
    det = AnomalyDetector("plane")
    events = _fly_north_with_offset(det, offset_m=120.0, ramp_s=15.0, hold_s=30.0, clear_s=20.0)
    r6 = [a for a in events if a.rule_id == "R6_DRIFT"]
    assert any(a.state == "TRIGGERED" for a in r6)
    # Once the offset returns to zero the latch must release.
    assert any(a.state == "RESOLVED" for a in r6)


def _fly_circle_no_spoof(det, v=22.0, dt=0.25, warm_s=22.0, turn_s=60.0, radius_m=200.0):
    """Fly a constant-rate circle with GPS perfectly consistent with EKF velocity
    (no spoof). Turning alone must not accumulate a held-offset gap."""
    emitted = []
    omega = v / radius_m
    mpd_lon = MPD_LAT * math.cos(math.radians(LAT0))
    n_m = e_m = 0.0
    t = 0.0
    end = warm_s + turn_s
    while t <= end + 1e-9:
        heading = omega * t
        vx = v * math.cos(heading)
        vy = v * math.sin(heading)
        n_m += vx * dt
        e_m += vy * dt
        lat = LAT0 + n_m / MPD_LAT
        lon = LON0 + e_m / mpd_lon
        emitted += det.process_frame(
            make_frame(t=t, raw_lat=lat, raw_lon=lon, fused_lat=lat, fused_lon=lon,
                       alt_rel=50.0, groundspeed=v, airspeed=v, vx=vx, vy=vy)
        )
        t += dt
    return emitted


def test_r6_turning_without_spoof_no_alarm():
    det = AnomalyDetector("plane")
    events = _fly_circle_no_spoof(det)
    assert not any(a.rule_id == "R6_DRIFT" for a in events)
