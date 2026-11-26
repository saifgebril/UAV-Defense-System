from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

from course_monitor.config import load_course
from course_monitor.geo import project_point_to_route
from tlog_builder import TlogBuilder

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import course_from_tlog as tool  # noqa: E402

PER_DEG = 111194.92664455873


def l_shaped_flight(path):
    b = TlogBuilder(path)
    b.heartbeat()
    lat0, lon0 = -35.0, 149.0
    for step in range(60):  # 300 m east, then 300 m north, a position every 5 m
        b.frame(lat0, lon0 + (step * 5.0) / (PER_DEG * math.cos(math.radians(lat0))))
    lon_end = lon0 + 295.0 / (PER_DEG * math.cos(math.radians(lat0)))
    for step in range(1, 61):
        b.frame(lat0 + (step * 5.0) / PER_DEG, lon_end)
    return b.close()


def test_course_from_tlog_keeps_the_corner_and_stays_on_the_flight_path(tmp_path) -> None:
    tlog = l_shaped_flight(tmp_path / "f.tlog")
    out = tmp_path / "f.waypoints"
    assert tool.main([str(tlog), "-o", str(out)]) == 0
    course = load_course(out)
    assert 3 <= len(course.waypoints) <= 5  # start, corner, end
    assert course.waypoints[0].name == "HOME"
    for lat, lon, _ in tool.read_positions(tlog):
        assert project_point_to_route(course, lat, lon).distance_m <= 10.5


def test_course_from_tlog_errors_are_reported(tmp_path, capsys) -> None:
    empty = tmp_path / "empty.tlog"
    empty.write_bytes(b"")
    assert tool.main([str(empty), "-o", str(tmp_path / "x.waypoints")]) == 1
    assert "fewer than two" in capsys.readouterr().err


def test_simplify_keeps_endpoints_and_drops_collinear_points() -> None:
    xy = [(float(i), 0.0) for i in range(10)]
    assert tool.simplify(xy, 1.0) == [0, 9]
    assert tool.simplify([(0, 0), (5, 5), (10, 0)], 1.0) == [0, 1, 2]
