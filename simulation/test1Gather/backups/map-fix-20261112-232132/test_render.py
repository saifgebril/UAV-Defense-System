from __future__ import annotations

import logging

from conftest import FakeClock, feed, make_config
from course_monitor.monitor import CourseMonitor
from course_monitor.render_map import MapRenderer


def make_monitor(tmp_path, clock: FakeClock, **kwargs) -> CourseMonitor:
    return CourseMonitor(
        make_config(tmp_path, **kwargs),
        clock=clock.monotonic,
        wall_clock=clock.wall,
    )


def test_render_ok_view_contains_map_and_details(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    feed(monitor, 0.0, 0.002)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")
    assert path.exists()
    assert "Intended route" in html
    assert "Traveled track" in html
    assert "Current position (live)" in html
    assert "GPS COURSE MONITOR" in html
    assert "Cross-track error" in html
    assert "m/s" in html
    assert "deg" in html
    assert "Latitude" in html
    assert "Last position update" in html
    assert "READ-ONLY MONITOR" in html
    assert "window.setTimeout" in html
    assert not path.with_name(path.name + ".tmp").exists()


def test_render_stale_view_labels_last_known(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    clock.advance(6.0)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")
    assert "STALE" in html
    assert "LAST KNOWN" in html
    assert "NOT CURRENT" in html
    assert "Current position (live)" not in html
    assert "Cross-track error: <b>&mdash; m</b>" in html


def test_render_invalid_fix_view(tmp_path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    feed(monitor, 0.0, 0.002, fix_type=1)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")
    assert "INVALID_FIX" in html
    assert "LAST KNOWN" in html
    assert "NOT CURRENT" in html
    assert "Current position (live)" not in html
