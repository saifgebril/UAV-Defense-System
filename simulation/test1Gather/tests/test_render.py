from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import replace
from pathlib import Path

from conftest import FakeClock, feed, make_config
from course_monitor.models import Course, MonitorStatus, TrackPoint, Waypoint
from course_monitor.monitor import CourseMonitor
from course_monitor.render_map import MapRenderer, _is_valid_coord


def make_monitor(tmp_path, clock: FakeClock, **kwargs) -> CourseMonitor:
    return CourseMonitor(
        make_config(tmp_path, **kwargs),
        clock=clock.monotonic,
        wall_clock=clock.wall,
    )


def state_path_for(html_path: Path) -> Path:
    return html_path.with_name(html_path.stem + "_state.json")


def read_state(html_path: Path) -> dict:
    return json.loads(state_path_for(html_path).read_text(encoding="utf-8"))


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
    assert "pollState" in html
    assert "setInterval" in html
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
    state = read_state(path)
    assert "STALE" in html
    assert "LAST KNOWN" in html
    assert "NOT CURRENT" in html
    assert "Cross-track error" in html
    # The stale view must not serialize a live position; only last-known.
    assert state["status"] == "STALE"
    assert state["lat"] is None
    assert state["lon"] is None
    assert state["cross_track_m"] is None
    assert state["last_known"] is not None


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
    state = read_state(path)
    assert "INVALID_FIX" in html
    assert "LAST KNOWN" in html
    assert "NOT CURRENT" in html
    assert state["status"] == "INVALID_FIX"
    assert state["lat"] is None
    assert state["lon"] is None
    assert state["last_known"] is not None


def test_initial_render_creates_html_and_state_files(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    state_path = state_path_for(path)
    assert path.exists()
    assert state_path.exists()
    assert state_path.name == "course_map_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["status"] == "OK"
    assert renderer.render(view) == path


def test_html_contains_static_elements_and_polling(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")
    assert "Intended route" in html
    assert "A (1)" in html  # waypoint tooltip
    assert "GPS COURSE MONITOR" in html
    assert "READ-ONLY MONITOR" in html
    assert "course_map_state.json" in html
    assert "pollState" in html
    assert "no-cache" in html
    assert "setInterval" in html
    assert "window.location.reload" not in html


def test_second_render_updates_state_not_html(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    first_view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(first_view)
    first_html = path.read_text(encoding="utf-8")
    first_mtime = path.stat().st_mtime_ns
    first_state = read_state(path)

    clock.advance(2.0)
    feed(monitor, 0.0, 0.003)
    second_view = monitor.snapshot()
    renderer.render(second_view)

    assert path.read_text(encoding="utf-8") == first_html
    assert path.stat().st_mtime_ns == first_mtime
    second_state = read_state(path)
    assert second_state["timestamp_utc"] != first_state["timestamp_utc"]


def test_ok_state_includes_current_position_and_projection(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    feed(monitor, 0.0, 0.002)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    state = read_state(path)
    assert state["status"] == "OK"
    assert isinstance(state["lat"], float)
    assert isinstance(state["lon"], float)
    assert state["projection"] is not None
    assert set(state["projection"]) == {
        "distance_m",
        "segment_index",
        "nearest_lat",
        "nearest_lon",
    }
    assert state["track_segments"]


def test_track_points_grouped_by_segment(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    grouped_view = replace(
        view,
        track=(
            TrackPoint(lat=0.0, lon=0.001, timestamp_utc=view.timestamp_utc, segment=0),
            TrackPoint(lat=0.0, lon=0.002, timestamp_utc=view.timestamp_utc, segment=2),
            TrackPoint(lat=0.0, lon=0.003, timestamp_utc=view.timestamp_utc, segment=2),
        ),
    )
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(grouped_view)
    state = read_state(path)
    segments = state["track_segments"]
    assert set(segments) == {"0", "2"}
    assert [p["segment"] for p in segments["0"]["points"]] == [0]
    assert [p["segment"] for p in segments["2"]["points"]] == [2, 2]
    assert len(segments["2"]["points"]) == 2


def test_projection_absent_serializes_null(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    no_projection = replace(view, projection=None, cross_track_m=None)
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(no_projection)
    state = read_state(path)
    assert state["projection"] is None
    assert state["cross_track_m"] is None


def test_optional_values_serialize_as_json_null(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    view = monitor.snapshot()  # NO_DATA: no telemetry received yet
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    state = read_state(path)
    assert state["status"] == "NO_DATA"
    for field in (
        "lat",
        "lon",
        "relative_altitude_m",
        "ground_speed_mps",
        "course_over_ground_deg",
        "eph_m",
        "epv_m",
        "projection",
        "last_known",
        "alert_text",
    ):
        assert state[field] is None, field
    assert state["track_segments"] == {}


def test_temp_files_are_cleaned_up(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    renderer.render(view)
    assert not path.with_name(path.name + ".tmp").exists()
    state_path = state_path_for(path)
    assert not state_path.with_name(state_path.name + ".tmp").exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_coordinate_validation() -> None:
    assert _is_valid_coord(0.0, 0.0)
    assert _is_valid_coord(-90.0, -180.0)
    assert _is_valid_coord(90.0, 180.0)
    assert not _is_valid_coord(None, 0.0)
    assert not _is_valid_coord(0.0, None)
    assert not _is_valid_coord(90.5, 0.0)
    assert not _is_valid_coord(-90.5, 0.0)
    assert not _is_valid_coord(0.0, 180.5)
    assert not _is_valid_coord(0.0, -180.5)
    assert not _is_valid_coord(float("nan"), 0.0)
    assert not _is_valid_coord(0.0, float("inf"))
    assert not _is_valid_coord("x", 0.0)


def test_render_handles_invalid_view_coordinates(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    invalid_view = replace(view, lat=95.0, lon=200.0)
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(invalid_view)
    assert path.exists()
    # Serialization preserves the raw values; the browser validates them.
    state = read_state(path)
    assert state["lat"] == 95.0
    assert state["lon"] == 200.0


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_js_retries_map_discovery_and_sets_initial_flag_only_after_apply(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")

    apply_body = _squash(
        html[html.index("function applyState(state)"):html.index("function pollState()")]
    )
    # A missing map is retried and blocks success until layers are applied.
    assert "if (map === null) { map = findMap(); }" in apply_body
    assert "if (map === null) { return false; }" in apply_body
    assert apply_body.index("map = findMap();") < apply_body.index("return true;")
    assert "initialStateApplied = true" not in apply_body

    poll_body = _squash(
        html[html.index("function pollState()"):html.index("function start()")]
    )
    assert (
        "if (!initialStateApplied && applied) { initialStateApplied = true; }"
        in poll_body
    )

    start_body = _squash(
        html[html.index("function start()"):html.index("if (document.readyState")]
    )
    # Immediate first poll plus periodic polling must be preserved.
    assert (
        "map = findMap(); pollState(); window.setInterval(pollState, REFRESH_MS);"
        in start_body
    )


def test_course_segments_invalid_endpoints_embedded_as_null(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    view = monitor.snapshot()
    course = Course(
        waypoints=(
            Waypoint(0.0, 0.0, "A"),
            Waypoint(0.0, 0.01, "B"),
            Waypoint(95.0, 0.02, "C"),  # out-of-range latitude
            Waypoint(0.0, 0.03, "D"),
        ),
        name="mixed-validity",
    )
    renderer = MapRenderer(monitor.config, course)
    path = renderer.render(view)
    html = path.read_text(encoding="utf-8")

    match = re.search(r"var COURSE_SEGMENTS = (.+?);", html)
    assert match is not None
    embedded = json.loads(match.group(1))
    # Index alignment is preserved: [valid A-B, invalid B-C, invalid C-D].
    assert embedded == [[[0.0, 0.0], [0.0, 0.01]], None, None]

    projection_body = _squash(
        html[html.index("function updateProjection(state)"):html.index("function updateCrossTrack(state)")]
    )
    # Both selected segment endpoints are validated before Leaflet sees them.
    assert "isValidCoord(start[0], start[1])" in projection_body
    assert "isValidCoord(end[0], end[1])" in projection_body
    assert "!Array.isArray(start) || !Array.isArray(end)" in projection_body


def test_state_json_is_strict_and_preserves_zero_values(tmp_path) -> None:
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock)
    feed(monitor, 0.0, 0.001)
    feed(monitor, 0.0, 0.002)
    view = monitor.snapshot()
    assert view.status is MonitorStatus.OK
    assert view.projection is not None
    sanitized = replace(
        view,
        lat=float("nan"),
        lon=float("inf"),
        relative_altitude_m=float("-inf"),
        ground_speed_mps=0.0,
        course_over_ground_deg=0.0,
        age_s=0.0,
        cross_track_m=0.0,
        eph_m=float("nan"),
        epv_m=float("inf"),
        projection=replace(
            view.projection,
            distance_m=float("nan"),
            nearest_lat=float("inf"),
            nearest_lon=float("-inf"),
        ),
        track=(
            TrackPoint(
                lat=float("nan"),
                lon=float("inf"),
                timestamp_utc=view.timestamp_utc,
                segment=0,
            ),
        ),
        last_known=TrackPoint(
            lat=float("inf"),
            lon=float("nan"),
            timestamp_utc=view.timestamp_utc,
            segment=0,
        ),
    )
    renderer = MapRenderer(monitor.config, monitor.course)
    path = renderer.render(sanitized)

    text = state_path_for(path).read_text(encoding="utf-8")
    assert "NaN" not in text
    assert "Infinity" not in text

    state = json.loads(text)
    for field in (
        "lat",
        "lon",
        "relative_altitude_m",
        "eph_m",
        "epv_m",
    ):
        assert state[field] is None, field
    # Valid zeros must survive sanitization.
    assert state["ground_speed_mps"] == 0.0
    assert state["course_over_ground_deg"] == 0.0
    assert state["age_s"] == 0.0
    assert state["cross_track_m"] == 0.0
    assert state["projection"]["distance_m"] is None
    assert state["projection"]["nearest_lat"] is None
    assert state["projection"]["nearest_lon"] is None
    assert state["track_segments"]["0"]["points"][0]["lat"] is None
    assert state["track_segments"]["0"]["points"][0]["lon"] is None
    assert state["last_known"]["lat"] is None
    assert state["last_known"]["lon"] is None
