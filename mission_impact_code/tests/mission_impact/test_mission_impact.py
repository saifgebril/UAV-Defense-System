import sys, copy, pathlib
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
from shared.mission_impact import *  # noqa
from shared.mission_impact.geo import haversine_m
from shared.mission_impact.impact import classify
from shared.mission_impact.waypoints import load_waypoints_file

WPS = [Waypoint(0, "HOME", -35.363262, 149.165237, 0), Waypoint(1, "WP1", -35.355, 149.165, 100),
       Waypoint(2, "WP2", -35.355, 149.175, 100), Waypoint(3, "WP3", -35.365, 149.175, 100)]
POS = dict(lat=-35.3551, lon=149.1751)  # just off WP2... within a few metres of it


def alert(rule, msg="", **kw):
    return {"alert_id": "a1", "timestamp": 10.0, "rule": rule, "severity": "critical", "message": msg, **POS, **kw}


def test_nearest_and_distance():
    r = assess_mission_impact(alert("gps_jump"), WPS)
    aw = r["affected_waypoint"]
    assert aw["name"] == "WP2" and aw["distance_m"] == pytest.approx(haversine_m(-35.3551, 149.1751, -35.355, 149.175), abs=0.2)
    assert aw["next"]["name"] in ("WP2", "WP3")


@pytest.mark.parametrize("rule,msg,frag", [
    ("gps_jump", "", "may be spoofed"), ("GPS_EKF_DIVERGENCE", "", "disagrees with GPS"),
    ("gps_stale", "", "GPS data lost"), ("invalid_gps_fix", "", "fix invalid"),
    ("link_loss", "heartbeat lost", "Telemetry link lost"), ("course_deviation", "", "off the planned route"),
    ("brand_new_rule", "???", "may affect the mission")])
def test_impact_texts(rule, msg, frag):
    r = assess_mission_impact(alert(rule, msg), WPS)
    assert frag in r["impact"] and r["severity"] == "critical"


def test_input_not_modified():
    a = alert("gps_jump"); b = copy.deepcopy(a)
    assess_mission_impact(a, WPS)
    assert a == b


def test_missing_position_and_last_known():
    a = alert("gps_stale"); a.pop("lat"); a.pop("lon")
    r = assess_mission_impact(a, WPS)
    assert r["affected_waypoint"] is None and r["impact"]
    r2 = assess_mission_impact(a, WPS, last_known=POS)
    assert r2["affected_waypoint"]["name"] == "WP2"


def test_empty_and_garbage():
    assert assess_mission_impact(alert("x"), [])["affected_waypoint"] is None
    assert assess_mission_impact(None, WPS)["impact"]
    assert assess_mission_impact(alert("x", lat="bad"), WPS)["affected_waypoint"] is None


def test_loader_waypoints(tmp_path):
    p = tmp_path / "m.waypoints"
    p.write_text("QGC WPL 110\n0\t1\t0\t16\t0\t0\t0\t0\t-35.363262\t149.165237\t584\t1\n"
                 "1\t0\t3\t22\t15\t0\t0\t0\t-35.363\t149.165\t100\t1\n"
                 "2\t0\t3\t178\t0\t12\t0\t0\t0\t0\t0\t1\n"
                 "3\t0\t3\t16\t0\t0\t0\t0\t-35.35\t149.17\t100\t1\n")
    w = load_mission_waypoints(p)
    assert [x.name for x in w] == ["HOME", "WP1", "WP3"] and [x.index for x in w] == [0, 1, 2]


def test_loader_yaml(tmp_path):
    p = tmp_path / "course.yaml"
    p.write_text("waypoints:\n  - {name: A, lat: -35.36, lon: 149.16, alt_m: 50}\n  - {lat: -35.35, lon: 149.17}\n")
    w = load_mission_waypoints(p)
    assert w[0].name == "A" and w[1].name == "WP1"


def test_loader_bad(tmp_path):
    p = tmp_path / "bad.waypoints"; p.write_text("hello\n")
    with pytest.raises(ValueError, match="QGC WPL"):
        load_mission_waypoints(p)
    q = tmp_path / "bad.yaml"; q.write_text("waypoints:\n  - {lat: 99, lon: 0}\n")
    with pytest.raises(ValueError, match="bad coordinates"):
        load_mission_waypoints(q)
    with pytest.raises(ValueError):
        load_mission_waypoints(tmp_path / "x.txt")


def test_adapter():
    a = adapt_yassin_alert({"rule_name": "gps_jump", "description": "d", "telemetry_context": {"lat": 1, "lon": 2}})
    assert a["rule"] == "gps_jump" and a["lat"] == 1 and a["message"] == "d"


# ---- tests against the real team files (copied into tests/mission_impact/data) ----
DATA = pathlib.Path(__file__).resolve().parent / "data"


def test_real_course_yaml_loads():
    w = load_mission_waypoints(DATA / "course.yaml")
    assert [x.name for x in w][:3] == ["HOME", "NORTHWEST", "NORTHEAST"] and len(w) == 6
    assert all(x.alt_m == 0.0 for x in w)  # no altitude in the real file


@pytest.mark.parametrize("rule_id,frag", [
    ("R1_KINEMATIC", "may be spoofed"), ("R5_GPS_EKF_DIV", "disagrees with GPS"),
    ("R6_DRIFT", "Slow position drift"), ("R7_DRIFT", "Slow position drift"),
    ("R3_GPS_HEALTH", "GPS degraded"), ("R2_SPEED_DELTA", "Airspeed and groundspeed"),
    ("R4_VERTICAL", "may affect the mission"), ("R99_NEW", "may affect the mission")])
def test_rule_id_table(rule_id, frag):
    r = assess_mission_impact(alert("whatever", rule_id=rule_id), WPS)
    # rule_id decides; unknown rules with no keyword hint get the generic text
    assert frag in r["impact"]


def test_alert_type_field_wins():
    r = assess_mission_impact(alert("x", rule_id="R1_KINEMATIC", alert_type="gps_health"), WPS)
    assert "GPS degraded" in r["impact"]


def test_zero_zero_position_is_no_position():
    a = alert("x", rule_id="R1_KINEMATIC"); a["lat"] = a["lon"] = 0.0
    assert assess_mission_impact(a, WPS)["affected_waypoint"] is None
    assert assess_mission_impact(a, WPS, last_known=POS)["affected_waypoint"]["name"] == "WP2"


def _real_alerts(name):
    import json
    return json.loads((DATA / f"alerts_{name}.json").read_text())


@pytest.mark.parametrize("name", ["sc01", "sc01b", "sc02"])
def test_real_alerts_through_adapter(name, capsys):
    wps = load_mission_waypoints(DATA / "course.yaml")
    raw = _real_alerts(name)
    with capsys.disabled():
        print(f"\n--- {name} ({len(raw)} alerts) ---")
    for a in raw:
        before = copy.deepcopy(a)
        r = assess_mission_impact(adapt_yassin_alert(a), wps)
        assert a == before
        assert r["affected_waypoint"] and "may affect the mission" not in r["impact"]
        assert r["severity"] == a["severity"]
    for a in raw[:5]:
        r = assess_mission_impact(adapt_yassin_alert(a), wps)
        with capsys.disabled():
            print(f"{a['rule_id']:15} {a['state']:9} -> {r['affected_waypoint']['name']:14} "
                  f"({r['affected_waypoint']['distance_m']:.0f} m) | {r['impact']}")


def test_geo_matches_course_monitor():
    cm = pytest.importorskip("course_monitor.geo")
    from course_monitor.models import Course, Waypoint as W
    from shared.mission_impact.geo import distance_to_segment_m
    pts = [(-35.3596, 149.1673), (-35.3612, 149.1681), (-35.3640, 149.1660),
           (-35.3625, 149.1700), (-35.3600, 149.1650)]
    wps = load_mission_waypoints(DATA / "course.yaml")
    course = Course(tuple(W(w.lat, w.lon, w.name) for w in wps))
    for lat, lon in pts:
        for w in wps:
            assert haversine_m(lat, lon, w.lat, w.lon) == pytest.approx(cm.haversine_m(lat, lon, w.lat, w.lon), abs=0.5)
        proj = cm.project_point_to_route(course, lat, lon)
        mine = min(distance_to_segment_m(lat, lon, a, b) for a, b in zip(wps, wps[1:]))
        assert mine == pytest.approx(proj.distance_m, abs=0.5)


# ---- heartbeat repeats must never be typed as link loss ----
# The detector repeats every open alert as ACTIVE with the description "(Heartbeat) <text>".
def _repeat(rule_id, desc, rule_name="x"):
    return adapt_yassin_alert({"rule_id": rule_id, "rule_name": rule_name, "state": "ACTIVE", "severity": "WARNING",
                               "description": f"(Heartbeat) {desc}", "telemetry_context": dict(POS)})


@pytest.mark.parametrize("rule_id", ["R1_KINEMATIC", "R2_SPEED_DELTA", "R3_GPS_HEALTH", "R5_GPS_EKF_DIV", "R6_DRIFT",
                                     "R4_VERTICAL", "R7_ATTITUDE", "ML_ANOMALY", "R99_NEW"])
def test_heartbeat_repeat_is_not_link_loss(rule_id):
    r = assess_mission_impact(_repeat(rule_id, "Vertical rate does not match altitude change"), WPS)
    assert classify(_repeat(rule_id, "Vertical rate does not match altitude change")) != "link_loss"
    assert "link lost" not in r["impact"]


def test_heartbeat_repeat_without_rule_id_uses_the_rest_of_the_text():
    # The backend view has no rule_id: only rule + message. The marker must not decide the type.
    a = alert("Kinematic_GPS_Jump", "(Heartbeat) GPS position jump of 140 m")
    assert classify(a) == "gps_jump"


@pytest.mark.parametrize("rule_id,typ", [("M1_COURSE_DEVIATION", "course_deviation"), ("M2_GPS_STALE", "gps_lost"),
                                         ("M3_GPS_INVALID_FIX", "invalid_fix"), ("M4_LINK_LOSS", "link_loss")])
def test_course_monitor_rule_ids(rule_id, typ):
    assert classify(alert("whatever", rule_id=rule_id)) == typ


def test_real_link_loss_text_is_still_link_loss():
    # course_monitor M4 text, no rule_id
    assert classify(alert("Telemetry_Link_Loss", "Heartbeat lost: no MAVLink telemetry for 6.0 s")) == "link_loss"
