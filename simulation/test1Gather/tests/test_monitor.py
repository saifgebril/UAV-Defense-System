from __future__ import annotations

import logging

import pytest

from conftest import FakeClock, feed, gps_raw, global_position, make_config, north_offset_lat, vfr_hud
from course_monitor.monitor import CourseMonitor
from course_monitor.models import MonitorStatus


def make_monitor(tmp_path, clock: FakeClock, **kwargs) -> CourseMonitor:
    return CourseMonitor(
        make_config(tmp_path, **kwargs),
        clock=clock.monotonic,
        wall_clock=clock.wall,
    )


def test_initial_state_has_no_data(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.NO_DATA
    assert view.lat is None
    assert view.cross_track_m is None
    assert view.last_known is None
    assert view.fix_label == "UNKNOWN"
    assert "no GPS position" in view.status_detail


def test_valid_position_becomes_ok(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK
    assert view.lat == pytest.approx(0.0, abs=1e-9)
    assert view.lon == pytest.approx(0.001, abs=1e-9)
    assert view.fix_label == "3D"
    assert view.satellites == 12
    assert view.ground_speed_mps == pytest.approx(8.0)
    assert view.course_over_ground_deg == pytest.approx(0.0, abs=1.0)
    assert view.cross_track_m == pytest.approx(0.0, abs=0.1)
    assert view.age_s == pytest.approx(0.0, abs=1e-6)
    assert len(view.track) == 1
    assert view.last_known is not None
    assert view.alert_active is False


def test_course_over_ground_is_derived_when_gps_cog_is_unknown(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    monitor.ingest(gps_raw(0.0, 0.001, cog_cdeg=65535))
    monitor.ingest(global_position(0.0, 0.001))
    monitor.ingest(vfr_hud(8.0))
    first = monitor.snapshot()
    assert first.course_over_ground_deg is None
    monitor.ingest(gps_raw(0.0, 0.0011, cog_cdeg=65535))
    monitor.ingest(global_position(0.0, 0.0011))
    second = monitor.snapshot()
    assert second.course_over_ground_deg == pytest.approx(90.0, abs=0.1)


def test_stale_position_is_not_current(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    clock.advance(5.5)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.STALE
    assert view.lat is None
    assert view.lon is None
    assert view.ground_speed_mps is None
    assert view.course_over_ground_deg is None
    assert view.cross_track_m is None
    assert view.last_known is not None
    assert view.last_known.lat == pytest.approx(0.0)
    assert view.age_s == pytest.approx(5.5)
    assert "stale" in caplog.text.lower()
    assert "NOT current" in caplog.text

    caplog.clear()
    monitor.snapshot()
    assert "stale" not in caplog.text.lower()

    feed(monitor, 0.0, 0.0011)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK
    assert view.lat is not None


def test_invalid_fix_hides_current_position_and_keeps_track(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    before = monitor.snapshot()
    assert before.status == MonitorStatus.OK
    track_length = len(before.track)
    last_known = before.last_known

    feed(monitor, 0.0, 0.002, fix_type=1)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.INVALID_FIX
    assert view.lat is None
    assert view.lon is None
    assert view.cross_track_m is None
    assert view.last_known == last_known
    assert len(view.track) == track_length
    assert "GPS fix" in caplog.text

    feed(monitor, 0.0, 0.002, fix_type=3)
    recovered = monitor.snapshot()
    assert recovered.status == MonitorStatus.OK
    assert recovered.lat is not None
    assert len(recovered.track) >= track_length


def test_global_position_without_gps_fix_is_invalid(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    monitor.ingest(global_position(0.0, 0.001))
    monitor.ingest(vfr_hud(8.0))
    view = monitor.snapshot()
    assert view.status == MonitorStatus.INVALID_FIX
    assert view.lat is None
    assert view.fix_label == "UNKNOWN"
    assert len(view.track) == 0
    assert "fix quality unknown" in caplog.text

    monitor.ingest(gps_raw(0.0, 0.001))
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK
    assert view.lat is not None
    assert len(view.track) == 1


def test_invalid_coordinates_are_rejected(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    before = monitor.snapshot()
    monitor.ingest(gps_raw(0.0, 0.0))
    monitor.ingest(global_position(0.0, 0.0))
    view = monitor.snapshot()
    assert view.status == MonitorStatus.INVALID_FIX
    assert view.lat is None
    assert view.last_known == before.last_known
    assert len(view.track) == len(before.track)


def test_stale_fix_data_invalid_even_with_fresh_position(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    clock.advance(5.5)
    monitor.ingest(global_position(0.0, 0.0015))
    view = monitor.snapshot()
    assert view.status == MonitorStatus.INVALID_FIX
    assert view.lat is None
    assert "fix quality data is stale" in view.status_detail
    monitor.ingest(gps_raw(0.0, 0.0015))
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK


def test_deviation_alert_and_hysteresis(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, threshold_m=30.0, hysteresis_m=2.0)
    feed(monitor, 0.0, 0.001)
    assert monitor.snapshot().alert_active is False

    feed(monitor, north_offset_lat(50.0), 0.001)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK
    assert view.cross_track_m == pytest.approx(50.0, rel=1e-3)
    assert view.alert_active is True
    assert "exceeds threshold" in view.alert_text
    assert "ALERT" in caplog.text

    caplog.clear()
    feed(monitor, north_offset_lat(29.0), 0.001)
    view = monitor.snapshot()
    assert view.alert_active is True
    assert "cleared" not in caplog.text.lower()

    feed(monitor, north_offset_lat(27.0), 0.001)
    view = monitor.snapshot()
    assert view.alert_active is False
    assert view.alert_text is None
    assert "cleared" in caplog.text.lower()


def test_deviation_alert_clears_when_position_becomes_stale(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, threshold_m=30.0, hysteresis_m=2.0)
    feed(monitor, north_offset_lat(50.0), 0.001)
    assert monitor.snapshot().alert_active is True

    caplog.clear()
    clock.advance(6.0)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.STALE
    assert view.alert_active is False
    assert view.alert_text is None
    assert "telemetry is not current" in caplog.text


def test_system_id_filter(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    feed(monitor, 0.0, 0.001, sysid=2)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.NO_DATA
    assert view.track == ()
    feed(monitor, 0.0, 0.001, sysid=1)
    assert monitor.snapshot().status == MonitorStatus.OK


def test_track_deduplicates_stationary_positions(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    for _ in range(5):
        feed(monitor, 0.0, 0.001)
        monitor.snapshot()
    assert len(monitor.snapshot().track) == 1
    feed(monitor, 0.0, 0.002)
    assert len(monitor.snapshot().track) == 2


def test_track_starts_new_segment_after_stale_gap(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    feed(monitor, 0.0, 0.002)
    assert [point.segment for point in monitor.snapshot().track] == [0, 0]

    clock.advance(6.0)
    assert monitor.snapshot().status == MonitorStatus.STALE

    feed(monitor, 0.0, 0.003)
    view = monitor.snapshot()
    assert view.status == MonitorStatus.OK
    assert [point.segment for point in view.track] == [0, 0, 1]


def test_track_is_bounded(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, min_spacing_m=0.5)
    monitor._track = type(monitor._track)(monitor._track, maxlen=3)
    for index in range(10):
        feed(monitor, 0.0, 0.001 * (index + 1))
        monitor.snapshot()
    assert len(monitor.snapshot().track) <= 3


def test_fix_recovery_after_stale_logs_recovery(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    clock.advance(6.0)
    assert monitor.snapshot().status == MonitorStatus.STALE
    caplog.clear()
    feed(monitor, 0.0, 0.0011)
    assert monitor.snapshot().status == MonitorStatus.OK
    assert "recovered" in caplog.text.lower()
