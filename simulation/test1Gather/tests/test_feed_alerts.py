from __future__ import annotations

import csv
import json
import math
from dataclasses import replace

import pytest

from conftest import (
    FakeClock,
    FakeMessage,
    feed,
    global_position,
    gps_raw,
    heartbeat,
    make_config,
    north_offset_lat,
    vfr_hud,
)
from course_monitor.alerts import AlertEmitter, Condition
from course_monitor.feed import TelemetryFeed
from course_monitor.models import MonitorStatus
from course_monitor.monitor import CourseMonitor
from course_monitor.storage import CSV_HEADERS


def make_monitor(tmp_path, clock: FakeClock, *, thresholds=None, **kwargs) -> CourseMonitor:
    config = make_config(tmp_path, **kwargs)
    if thresholds:
        config = replace(config, thresholds=replace(config.thresholds, **thresholds))
    return CourseMonitor(config, clock=clock.monotonic, wall_clock=clock.wall)


def plane_heartbeat(**kw):
    message = heartbeat(**kw)
    message.type = 1
    return message


def log_dir(tmp_path):
    return tmp_path / "results" / "logs"


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ---------------------------------------------------------------- telemetry feed
def test_feed_waits_until_all_sources_were_seen() -> None:
    feed_ = TelemetryFeed(None)
    assert feed_.update(plane_heartbeat()) is False
    assert feed_.update(global_position(0.0, 0.001)) is False  # no GPS_RAW_INT yet
    assert feed_.build_record() is None
    feed_.update(gps_raw(0.0, 0.001))
    assert feed_.update(global_position(0.0, 0.001)) is False  # no VFR_HUD yet
    feed_.update(vfr_hud(8.0))
    assert feed_.update(global_position(0.0, 0.001)) is True
    assert feed_.build_record() is not None


def test_feed_record_has_detector_and_dashboard_fields() -> None:
    feed_ = TelemetryFeed(None)
    feed_.update(plane_heartbeat())
    feed_.update(gps_raw(-35.36, 149.16, fix_type=3, satellites=11, eph_cm=130))
    feed_.update(vfr_hud(21.5))
    feed_.update(global_position(-35.3601, 149.1601, vx_cms=1500, vy_cms=2000, hdg_cdeg=9000,
                                 relative_alt_mm=60500, alt_mm=100000))
    record = feed_.build_record({"cross_track_m": 4.2})
    # field names used by ares_anomaly_detector (SchemaAdapter aliases)
    assert record["raw_lat"] == pytest.approx(-35.36)
    assert record["raw_lon"] == pytest.approx(149.16)
    assert record["lat"] == pytest.approx(-35.3601)
    assert record["lon"] == pytest.approx(149.1601)
    assert record["alt_relative"] == pytest.approx(60.5)
    assert record["airspeed"] == pytest.approx(21.5)
    assert record["groundspeed_fused"] == pytest.approx(25.0)
    assert record["gps_fix_type"] == 3 and record["satellites_visible"] == 11
    assert record["eph"] == pytest.approx(1.3)
    assert record["is_armed"] == 1 and "flight_mode" in record and "relative_time_sec" in record
    # names planned for the dashboard / API
    assert record["vehicle_type"] == "plane"
    assert record["groundspeed"] == record["groundspeed_fused"]
    assert record["alt"] == record["alt_relative"]
    assert record["satellites"] == 11 and record["armed"] is True
    assert record["heading"] == pytest.approx(90.0)
    assert record["cross_track_m"] == 4.2
    json.dumps(record, allow_nan=False)  # strictly valid JSON


def test_feed_keeps_poor_gps_rows_so_jamming_is_visible() -> None:
    feed_ = TelemetryFeed(None)
    feed_.update(plane_heartbeat())
    feed_.update(gps_raw(-35.36, 149.16, fix_type=1, satellites=3, eph_cm=550))
    feed_.update(vfr_hud(20.0))
    feed_.update(global_position(-35.36, 149.16))
    record = feed_.build_record()
    assert record["gps_fix_type"] == 1 and record["satellites_visible"] == 3
    assert record["eph"] == pytest.approx(5.5)


def test_feed_unknown_values_become_null() -> None:
    feed_ = TelemetryFeed(None)
    feed_.update(plane_heartbeat())
    feed_.update(gps_raw(-35.36, 149.16, eph_cm=65535, satellites=255))
    feed_.update(vfr_hud(20.0))
    feed_.update(global_position(-35.36, 149.16, vx_cms=32767, hdg_cdeg=65535))
    record = feed_.build_record()
    assert record["eph"] is None and record["satellites_visible"] is None
    assert record["vx"] is None and record["groundspeed_fused"] is None and record["heading"] is None


def test_feed_ignores_ground_station_heartbeat() -> None:
    feed_ = TelemetryFeed(None)
    feed_.update(plane_heartbeat(base_mode=128))
    gcs = FakeMessage("HEARTBEAT", _sysid=255, type=6, autopilot=8, base_mode=0, custom_mode=0, system_status=4)
    feed_.update(gcs)
    assert feed_.armed is True and feed_.vehicle_type == "plane"


@pytest.mark.parametrize("mav_type, expected", [(1, "plane"), (2, "copter"), (13, "copter"), (10, "rover"), (99, "type_99")])
def test_vehicle_type_classes(mav_type, expected) -> None:
    feed_ = TelemetryFeed(None)
    message = heartbeat()
    message.type = mav_type
    feed_.update(message)
    assert feed_.vehicle_type == expected


def test_feed_writes_jsonl_and_atomic_latest(tmp_path) -> None:
    feed_ = TelemetryFeed(tmp_path / "out", run_stamp="t")
    feed_.update(plane_heartbeat())
    feed_.update(gps_raw(-35.36, 149.16))
    feed_.update(vfr_hud(20.0))
    feed_.update(global_position(-35.36, 149.16))
    feed_.write(feed_.build_record())
    feed_.close()
    lines = read_jsonl(tmp_path / "out" / "telemetry_feed_t.jsonl")
    latest = json.loads((tmp_path / "out" / "latest_telemetry.json").read_text())
    assert lines == [latest]
    assert not list((tmp_path / "out").glob("*.tmp"))


# ---------------------------------------------------------------- alert lifecycle
def condition(text="x", severity="WARNING"):
    return Condition(severity=severity, description=text, observed=1.0, threshold=0.5, unit="m", hint="h")


def test_alert_lifecycle_trigger_repeat_resolve(tmp_path) -> None:
    emitter = AlertEmitter(tmp_path, repeat_s=10.0, run_stamp="t")
    ctx = {"flight_mode": "AUTO", "is_armed": True, "lat": 1.0, "lon": 2.0, "alt_rel_m": 50.0, "groundspeed_mps": 20.0}
    assert emitter.observe(0.0, 0.0, 100.0, {}, ctx) == []
    first = emitter.observe(1.0, 1.0, 101.0, {"M1_COURSE_DEVIATION": condition()}, ctx)
    assert [e["state"] for e in first] == ["TRIGGERED"]
    assert first[0]["alert_id"] == "MON-M1-001" and first[0]["source"] == "course_monitor"
    assert emitter.observe(5.0, 5.0, 105.0, {"M1_COURSE_DEVIATION": condition()}, ctx) == []
    repeat = emitter.observe(12.0, 12.0, 112.0, {"M1_COURSE_DEVIATION": condition()}, ctx)
    assert [e["state"] for e in repeat] == ["ACTIVE"]
    done = emitter.observe(13.0, 13.0, 113.0, {}, ctx)
    assert [e["state"] for e in done] == ["RESOLVED"] and done[0]["severity"] == "INFO"
    again = emitter.observe(20.0, 20.0, 120.0, {"M1_COURSE_DEVIATION": condition()}, ctx)
    assert again[0]["alert_id"] == "MON-M1-002"
    emitter.close()
    events = read_jsonl(tmp_path / "alerts_t.jsonl")
    assert [e["state"] for e in events] == ["TRIGGERED", "ACTIVE", "RESOLVED", "TRIGGERED"]
    assert json.loads((tmp_path / "latest_alerts.json").read_text()) == events


def test_alert_shape_matches_the_detector_contract(tmp_path) -> None:
    emitter = AlertEmitter(tmp_path, run_stamp="t")
    ctx = {"flight_mode": None, "is_armed": None, "lat": None, "lon": None, "alt_rel_m": None, "groundspeed_mps": None}
    (event,) = emitter.observe(0.0, 0.0, 1.0, {"M4_LINK_LOSS": condition("Heartbeat lost", "CRITICAL")}, ctx)
    assert set(event) >= {
        "alert_id", "timestamp", "flight_time_s", "state", "rule_id", "rule_name", "severity", "confidence",
        "description", "telemetry_context", "metrics", "mitigation_hint",
    }
    assert set(event["telemetry_context"]) == {"flight_mode", "is_armed", "lat", "lon", "alt_rel_m", "groundspeed_mps"}
    assert set(event["metrics"]) == {"observed_value", "baseline_threshold", "unit", "consecutive_violations"}
    assert event["telemetry_context"]["flight_mode"] == "UNKNOWN"


# ---------------------------------------------------------------- monitor alerts
def events_of(tmp_path):
    return read_jsonl(next(log_dir(tmp_path).glob("alerts_*.jsonl")))


def test_course_deviation_alert_event_and_live_text(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, north_offset_lat(10.0), 0.005)
    feed(monitor, north_offset_lat(45.0), 0.005)
    assert monitor._alert_text == "cross-track error 45.0 m exceeds threshold 30.0 m"
    feed(monitor, north_offset_lat(60.0), 0.005)
    assert monitor._alert_text == "cross-track error 60.0 m exceeds threshold 30.0 m"  # text follows the error
    feed(monitor, north_offset_lat(5.0), 0.005)
    events = events_of(tmp_path)
    assert [(e["rule_id"], e["state"]) for e in events] == [
        ("M1_COURSE_DEVIATION", "TRIGGERED"), ("M1_COURSE_DEVIATION", "RESOLVED")]
    assert events[0]["metrics"]["observed_value"] == pytest.approx(45.0, abs=0.2)
    assert "course" in events[0]["description"].lower()


def test_invalid_fix_and_stale_alert_events(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.005)
    feed(monitor, 0.0, 0.005, fix_type=1)
    assert monitor.snapshot().status == MonitorStatus.INVALID_FIX
    feed(monitor, 0.0, 0.005)  # recovered
    clock.advance(6.0)
    monitor.snapshot()
    rules = [(e["rule_id"], e["state"]) for e in events_of(tmp_path)]
    assert ("M3_GPS_INVALID_FIX", "TRIGGERED") in rules and ("M3_GPS_INVALID_FIX", "RESOLVED") in rules
    assert ("M2_GPS_STALE", "TRIGGERED") in rules
    invalid = next(e for e in events_of(tmp_path) if e["rule_id"] == "M3_GPS_INVALID_FIX")
    assert invalid["severity"] == "CRITICAL" and "invalid" in invalid["description"].lower()


def test_link_loss_alert_uses_message_silence_and_last_position(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.005)
    clock.advance(2.0)
    monitor.snapshot()
    assert not [e for e in events_of(tmp_path) if e["rule_id"] == "M4_LINK_LOSS"]
    clock.advance(2.0)  # 4 s of silence > 3 s default
    monitor.snapshot()
    link = [e for e in events_of(tmp_path) if e["rule_id"] == "M4_LINK_LOSS"]
    assert [e["state"] for e in link] == ["TRIGGERED"]
    assert link[0]["telemetry_context"]["lon"] == pytest.approx(0.005)
    feed(monitor, 0.0, 0.0051)
    assert [e["state"] for e in events_of(tmp_path) if e["rule_id"] == "M4_LINK_LOSS"] == ["TRIGGERED", "RESOLVED"]


def test_alerts_respect_stale_and_invalid_switches(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, thresholds={"alert_on_stale": False, "alert_on_invalid_fix": False})
    feed(monitor, 0.0, 0.005)
    feed(monitor, 0.0, 0.005, fix_type=1)
    clock.advance(6.0)
    monitor.snapshot()
    rules = {e["rule_id"] for e in events_of(tmp_path)}
    assert rules <= {"M4_LINK_LOSS"}


def test_feed_can_be_disabled(tmp_path) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    config = replace(config, feed=replace(config.feed, enabled=False))
    monitor = CourseMonitor(config, clock=clock.monotonic, wall_clock=clock.wall)
    feed(monitor, 0.0, 0.005)
    assert not list(log_dir(tmp_path).glob("telemetry_feed_*"))
    assert not list(log_dir(tmp_path).glob("alerts_*"))


# ---------------------------------------------------------------- classic log files
def test_log_has_one_row_per_new_position_not_per_message(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    for step in range(5):
        monitor.ingest(plane_heartbeat())
        feed(monitor, 0.0, 0.005 + step * 1e-5)  # 3 messages, 1 position
        monitor.tick()
        monitor.tick()  # extra loop passes must not add rows
        clock.advance(0.25)
    monitor._storage.close()
    rows = list(csv.DictReader(next(log_dir(tmp_path).glob("telemetry_2*.csv")).open()))
    assert len(rows) == 5


def test_degraded_status_is_logged_at_one_row_per_second(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.005)
    monitor.tick()
    for _ in range(36):  # 9 s of silence (stale after 5 s), ticking every 0.25 s
        clock.advance(0.25)
        monitor.tick()
    monitor._storage.close()
    rows = list(csv.DictReader(next(log_dir(tmp_path).glob("telemetry_2*.csv")).open()))
    # first row, the OK->STALE transition, then about one row per second
    assert 4 <= len(rows) <= 8


def test_csv_columns_are_only_appended(tmp_path) -> None:
    original = [
        "timestamp_utc", "monotonic_time", "status", "status_detail", "lat", "lon", "relative_altitude_m",
        "ground_speed_mps", "course_over_ground_deg", "fix_type", "fix_label", "satellites", "cross_track_m",
        "threshold_m", "alert_active", "alert_text", "mode", "armed",
    ]
    assert CSV_HEADERS[: len(original)] == original
    assert {"time_boot_ms", "vehicle_type", "altitude_msl_m", "eph_m", "epv_m",
            "position_source", "speed_source", "cog_source"} <= set(CSV_HEADERS[len(original):])


def test_csv_rows_carry_uav_time_vehicle_type_and_sources(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    monitor.ingest(plane_heartbeat())
    message = global_position(0.0, 0.005)
    message.time_boot_ms = 123456
    monitor.ingest(gps_raw(0.0, 0.005))
    monitor.ingest(message)
    monitor.tick()
    monitor._storage.close()
    row = next(csv.DictReader(next(log_dir(tmp_path).glob("telemetry_2*.csv")).open()))
    assert row["time_boot_ms"] == "123456" and row["vehicle_type"] == "plane"
    assert row["position_source"] == "GLOBAL_POSITION_INT" and row["eph_m"] == "1.2"


# ---------------------------------------------------------------- plane corner allowance
def arc_path(radius_m: float, corner_east_m: float = 1100.0, step_deg: float = 3.0):
    """Straight east leg, then a circular fillet of `radius_m` into a north leg."""
    points = []
    east = 50.0
    while east < corner_east_m - radius_m:
        points.append((0.0, east))
        east += 25.0
    angle = -90.0
    while angle <= 0.0:
        rad = math.radians(angle)
        points.append((radius_m + radius_m * math.sin(rad), corner_east_m - radius_m + radius_m * math.cos(rad)))
        angle += step_deg
    north = radius_m + 25.0
    while north < 1100.0:
        points.append((north, corner_east_m))
        north += 25.0
    return points


def run_path(tmp_path, points, thresholds):
    from course_monitor.models import Course, Waypoint

    per_deg = 111194.92664455873
    course = Course(name="L", waypoints=(
        Waypoint(0.0, 0.0001, "A"), Waypoint(0.0, 1100.0 / per_deg, "B"), Waypoint(1100.0 / per_deg, 1100.0 / per_deg, "C")))
    clock = FakeClock()
    config = make_config(tmp_path, course=course)
    config = replace(config, thresholds=replace(config.thresholds, **thresholds))
    monitor = CourseMonitor(config, clock=clock.monotonic, wall_clock=clock.wall)
    alerted = False
    worst = 0.0
    for north, east in points:
        feed(monitor, north / per_deg, east / per_deg)
        clock.advance(0.5)
        alerted = alerted or monitor._alert_active
        if monitor._cross_track_m is not None:
            worst = max(worst, monitor._cross_track_m)
    return alerted, worst


def test_wide_plane_turn_false_alarms_without_allowance_and_not_with_it(tmp_path) -> None:
    points = arc_path(140.0)  # a 90 degree turn of radius 140 m cuts the corner by ~41 m
    alarmed, worst = run_path(tmp_path / "a", points, {})
    assert worst > 35.0 and alarmed
    alarmed, worst = run_path(tmp_path / "b", points, {"corner_radius_m": 150.0, "corner_allowance_m": 35.0})
    assert worst > 35.0 and not alarmed


def test_allowance_does_not_hide_real_deviation_far_from_corners(tmp_path) -> None:
    points = [(60.0, east) for east in range(100, 500, 25)]  # 60 m off the first leg, far from any waypoint
    alarmed, _ = run_path(tmp_path, points, {"corner_radius_m": 150.0, "corner_allowance_m": 35.0})
    assert alarmed


def test_no_invalid_fix_alert_before_the_first_gps_message(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    monitor.ingest(global_position(0.0, 0.005))  # position first, GPS_RAW_INT not yet received
    clock.advance(0.2)
    monitor.ingest(gps_raw(0.0, 0.005))
    assert not [e for e in events_of(tmp_path) if e["rule_id"] == "M3_GPS_INVALID_FIX"]


def test_alert_only_when_armed_silences_ground_gps_alerts_but_not_link_loss(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, thresholds={"alert_only_when_armed": True})
    monitor.ingest(plane_heartbeat(base_mode=0))  # disarmed
    feed(monitor, 0.0, 0.005, fix_type=1)  # no GPS lock yet
    assert monitor.snapshot().status == MonitorStatus.INVALID_FIX
    clock.advance(6.0)  # and then silence
    monitor.snapshot()
    rules = {e["rule_id"] for e in events_of(tmp_path)}
    assert rules == {"M4_LINK_LOSS"}


def test_alert_only_when_armed_still_alerts_when_armed(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, thresholds={"alert_only_when_armed": True})
    monitor.ingest(plane_heartbeat(base_mode=128))
    feed(monitor, 0.0, 0.005, fix_type=1)
    assert "M3_GPS_INVALID_FIX" in {e["rule_id"] for e in events_of(tmp_path)}
