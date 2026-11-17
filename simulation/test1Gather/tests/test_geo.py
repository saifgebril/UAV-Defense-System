from __future__ import annotations

import math

import pytest

from course_monitor.geo import (
    destination_point,
    haversine_m,
    initial_bearing_deg,
    is_usable_position,
    project_point_to_route,
)
from course_monitor.models import Course, Waypoint


def test_haversine_equator_one_degree() -> None:
    distance = haversine_m(0.0, 0.0, 0.0, 1.0)
    assert distance == pytest.approx(111195.08, rel=1e-4)


def test_haversine_zero_distance() -> None:
    assert haversine_m(10.0, 20.0, 10.0, 20.0) == pytest.approx(0.0, abs=1e-9)


def test_initial_bearing_cardinal_directions() -> None:
    assert initial_bearing_deg(0.0, 0.0, 1.0, 0.0) == pytest.approx(0.0, abs=1e-6)
    assert initial_bearing_deg(0.0, 0.0, 0.0, 1.0) == pytest.approx(90.0, abs=1e-6)
    assert initial_bearing_deg(1.0, 0.0, 0.0, 0.0) == pytest.approx(180.0, abs=1e-6)
    assert initial_bearing_deg(0.0, 1.0, 0.0, 0.0) == pytest.approx(270.0, abs=1e-6)


def test_projection_on_route_is_zero() -> None:
    course = Course(
        name="east",
        waypoints=(Waypoint(0.0, 0.0), Waypoint(0.0, 0.01)),
    )
    result = project_point_to_route(course, 0.0, 0.005)
    assert result.distance_m == pytest.approx(0.0, abs=0.01)
    assert result.segment_index == 0
    assert result.nearest_lat == pytest.approx(0.0, abs=1e-9)
    assert result.nearest_lon == pytest.approx(0.005, abs=1e-9)


def test_projection_offset_distance_and_nearest_point() -> None:
    course = Course(
        name="east",
        waypoints=(Waypoint(0.0, 0.0), Waypoint(0.0, 0.01)),
    )
    offset_deg = 50.0 / 111194.92664455873
    result = project_point_to_route(course, offset_deg, 0.005)
    assert result.distance_m == pytest.approx(50.0, rel=1e-3)
    assert result.nearest_lat == pytest.approx(0.0, abs=1e-6)
    assert result.nearest_lon == pytest.approx(0.005, abs=1e-6)


def test_projection_beyond_endpoint_uses_endpoint_distance() -> None:
    course = Course(
        name="east",
        waypoints=(Waypoint(0.0, 0.0), Waypoint(0.0, 0.01)),
    )
    result = project_point_to_route(course, 0.0, -0.001)
    expected = haversine_m(0.0, 0.0, 0.0, -0.001)
    assert result.distance_m == pytest.approx(expected, rel=1e-6)
    assert result.nearest_lat == pytest.approx(0.0, abs=1e-9)
    assert result.nearest_lon == pytest.approx(0.0, abs=1e-9)


def test_projection_selects_nearest_leg() -> None:
    course = Course(
        name="L shape",
        waypoints=(
            Waypoint(0.0, 0.0),
            Waypoint(0.0, 0.01),
            Waypoint(0.01, 0.01),
        ),
    )
    result = project_point_to_route(course, 0.005, 0.0105)
    assert result.segment_index == 1
    assert result.distance_m == pytest.approx(0.0005 * 111194.92664455873, rel=1e-3)


def test_destination_point_round_trip() -> None:
    lat, lon = destination_point(0.0, 0.0, 90.0, 1000.0)
    assert haversine_m(0.0, 0.0, lat, lon) == pytest.approx(1000.0, rel=1e-9)
    assert lon == pytest.approx(math.degrees(1000.0 / 6371008.8), rel=1e-6)


def test_is_usable_position() -> None:
    assert is_usable_position(0.000001, 0.000001)
    assert not is_usable_position(0.0, 0.0)
    assert not is_usable_position(None, 1.0)
    assert not is_usable_position(91.0, 0.0)
    assert not is_usable_position(0.0, 181.0)
    assert not is_usable_position(float("nan"), 0.0)
    assert not is_usable_position(float("inf"), 0.0)
