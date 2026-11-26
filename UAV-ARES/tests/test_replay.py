from __future__ import annotations

import json

import pytest

from conftest import make_config
from course_monitor.monitor import CourseMonitor
from course_monitor.models import Course, Waypoint
from course_monitor.sources import ReplaySource, SourceError
from tlog_builder import TlogBuilder

LAT0 = 0.0
LON0 = 0.0
METERS_PER_DEG_LON = 111194.92664455873


def lon_at(meters_east: float) -> float:
    return LON0 + meters_east / METERS_PER_DEG_LON


def build_flight(path, *, seconds: int = 12, gap_after: float | None = None, gap_s: float = 0.0):
    """A plane flying east along the equator at 20 m/s, 4 frames per second."""
    b = TlogBuilder(path)
    east = 100.0  # (0, 0) is rejected as an unusable coordinate
    b.heartbeat()
    b.gcs_heartbeat()
    for step in range(int(seconds * 4)):
        if step % 4 == 0:
            b.heartbeat()
            b.gcs_heartbeat()
        b.frame(LAT0, lon_at(east), boot_ms=int(step * 250))
        east += 5.0
        if gap_after is not None and step == int(gap_after * 4):
            b.advance(gap_s)
    return b.close()


class FakeSleep:
    def __init__(self) -> None:
        self.real = 100.0
        self.calls: list[float] = []

    def clock(self) -> float:
        return self.real

    def sleep(self, seconds: float) -> None:
        self.calls.append(seconds)
        self.real += seconds


def test_replay_virtual_clock_follows_recorded_time(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=2)
    source = ReplaySource(path, speed=None)
    times = []
    while True:
        message = source.recv()
        if message is None:
            break
        times.append(source.clock())
    assert source.exhausted
    assert times[0] == 0.0
    assert times == sorted(times)
    assert times[-1] == pytest.approx(1.75, abs=0.01)
    assert source.wall_clock().timestamp() == pytest.approx(source.first_timestamp + 1.75, abs=0.01)


def test_replay_paced_sleeps_to_recorded_timing(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=2)
    fake = FakeSleep()
    source = ReplaySource(path, speed=2.0, sleep=fake.sleep, real_clock=fake.clock)
    while source.recv() is not None or not source.exhausted:
        pass
    # 1.75 s of recording at 2x = about 0.875 s of waiting
    assert sum(fake.calls) == pytest.approx(0.875, abs=0.02)


def test_replay_max_speed_never_sleeps(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=2)
    fake = FakeSleep()
    source = ReplaySource(path, speed=None, sleep=fake.sleep, real_clock=fake.clock)
    while source.recv() is not None or not source.exhausted:
        pass
    assert fake.calls == []


def test_replay_gap_is_seen_as_silence(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=4, gap_after=1.0, gap_s=6.0)
    source = ReplaySource(path, speed=None)
    silent_polls = 0
    while True:
        message = source.recv(timeout=0.5)
        if message is None:
            if source.exhausted:
                break
            silent_polls += 1
    # a 6 s outage polled in 0.5 s steps = about 12 empty receives
    assert 10 <= silent_polls <= 13


def test_replay_missing_file_and_bad_speed(tmp_path) -> None:
    with pytest.raises(SourceError, match="not found"):
        ReplaySource(tmp_path / "nope.tlog")
    path = build_flight(tmp_path / "f.tlog", seconds=1)
    with pytest.raises(SourceError, match="speed"):
        ReplaySource(path, speed=-1.0)


def make_replay_monitor(tmp_path, source: ReplaySource, **config_kwargs) -> tuple[CourseMonitor, "object"]:
    course = Course(name="east", waypoints=(Waypoint(0.0, 0.0, "A"), Waypoint(0.0, 0.05, "B")))
    config = make_config(tmp_path, course=course, **config_kwargs)
    return CourseMonitor(config, clock=source.clock, wall_clock=source.wall_clock), config


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_full_replay_through_monitor_writes_feed_and_ends(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=12)
    source = ReplaySource(path, speed=None)
    monitor, config = make_replay_monitor(tmp_path, source)
    monitor.run_source(source)

    log_dir = config.config_path.parent / "results" / "logs"
    feed_file = next(log_dir.glob("telemetry_feed_*.jsonl"))
    records = read_jsonl(feed_file)
    # one record per position message; the very first frame is skipped because the
    # HUD message that completes it arrives after the position message
    assert len(records) == 47
    first, last = records[0], records[-1]
    assert first["vehicle_type"] == "plane"
    assert first["armed"] is True and first["is_armed"] == 1
    assert first["gps_fix_type"] == 3
    assert first["airspeed"] == pytest.approx(21.0)
    assert last["relative_time_sec"] == pytest.approx(11.5, abs=0.02)
    assert all(r["cross_track_m"] is not None and r["cross_track_m"] < 1.0 for r in records)
    # ground-station heartbeats must not overwrite the aircraft's mode/armed state
    assert {r["flight_mode"] for r in records} == {first["flight_mode"]}
    assert all(r["armed"] for r in records)

    latest = json.loads((log_dir / "latest_telemetry.json").read_text())
    assert latest["timestamp"] == last["timestamp"]

    # classic CSV/JSONL: one row per position, not one per loop
    rows = next(log_dir.glob("telemetry_2*.csv")).read_text().splitlines()
    assert len(rows) - 1 <= 49  # 48 positions, not ~3 rows per loop


def test_replayed_outage_raises_link_loss_and_stale_then_resolves(tmp_path) -> None:
    path = build_flight(tmp_path / "f.tlog", seconds=14, gap_after=3.0, gap_s=8.0)
    source = ReplaySource(path, speed=None)
    monitor, config = make_replay_monitor(tmp_path, source)
    monitor.run_source(source)

    log_dir = config.config_path.parent / "results" / "logs"
    events = read_jsonl(next(log_dir.glob("alerts_*.jsonl")))
    by_rule = {}
    for event in events:
        by_rule.setdefault(event["rule_id"], []).append(event["state"])
    assert by_rule["M4_LINK_LOSS"] == ["TRIGGERED", "RESOLVED"]
    assert by_rule["M2_GPS_STALE"] == ["TRIGGERED", "RESOLVED"]
    link = next(e for e in events if e["rule_id"] == "M4_LINK_LOSS" and e["state"] == "TRIGGERED")
    assert link["severity"] == "CRITICAL"
    # the last known position is carried so mission impact can still locate the alert
    assert link["telemetry_context"]["lat"] is not None
    assert "heartbeat" in link["description"].lower()
