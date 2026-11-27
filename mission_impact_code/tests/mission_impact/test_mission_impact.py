import sys, copy, pathlib
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
from shared.mission_impact import *  # noqa
from shared.mission_impact.geo import haversine_m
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
