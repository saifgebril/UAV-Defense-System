from __future__ import annotations

import math

from .models import Course, RouteProjection

EARTH_RADIUS_M = 6371008.8


def normalize_deg(value: float) -> float:
    return value % 360.0


def is_valid_coordinate(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not math.isfinite(lat) or not math.isfinite(lon):
        return False
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return False
    return True


def is_usable_position(lat: float | None, lon: float | None) -> bool:
    if not is_valid_coordinate(lat, lon):
        return False
    assert lat is not None and lon is not None
    if abs(lat) < 1e-12 and abs(lon) < 1e-12:
        return False
    return True


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)
    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    return normalize_deg(math.degrees(math.atan2(y, x)))


def destination_point(lat: float, lon: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    phi1 = math.radians(lat)
    lambda1 = math.radians(lon)
    theta = math.radians(bearing_deg)
    delta = distance_m / EARTH_RADIUS_M
    sin_phi2 = math.sin(phi1) * math.cos(delta) + math.cos(phi1) * math.sin(delta) * math.cos(theta)
    sin_phi2 = min(1.0, max(-1.0, sin_phi2))
    phi2 = math.asin(sin_phi2)
    lambda2 = lambda1 + math.atan2(
        math.sin(theta) * math.sin(delta) * math.cos(phi1),
        math.cos(delta) - math.sin(phi1) * math.sin(phi2),
    )
    lon2 = (math.degrees(lambda2) + 540.0) % 360.0 - 180.0
    return math.degrees(phi2), lon2


def project_point_to_route(course: Course, lat: float, lon: float) -> RouteProjection:
    if len(course.waypoints) < 2:
        raise ValueError("course must contain at least two waypoints")

    lat0 = math.radians(lat)
    lon0 = math.radians(lon)
    cos_lat0 = max(1e-12, abs(math.cos(lat0)))

    def to_xy(point_lat: float, point_lon: float) -> tuple[float, float]:
        dlon = math.radians(point_lon) - lon0
        dlon = (dlon + math.pi) % (2.0 * math.pi) - math.pi
        x = EARTH_RADIUS_M * dlon * cos_lat0
        y = EARTH_RADIUS_M * (math.radians(point_lat) - lat0)
        return x, y

    best_distance = math.inf
    best_segment = 0
    best_x = 0.0
    best_y = 0.0

    for index, (start, end) in enumerate(course.segments):
        ax, ay = to_xy(start.lat, start.lon)
        bx, by = to_xy(end.lat, end.lon)
        vx = bx - ax
        vy = by - ay
        denom = vx * vx + vy * vy
        if denom <= 0.0:
            nx, ny = ax, ay
        else:
            t = -(ax * vx + ay * vy) / denom
            t = min(1.0, max(0.0, t))
            nx = ax + t * vx
            ny = ay + t * vy
        distance = math.hypot(nx, ny)
        if distance < best_distance:
            best_distance = distance
            best_segment = index
            best_x = nx
            best_y = ny

    nearest_lat = math.degrees(lat0 + best_y / EARTH_RADIUS_M)
    nearest_lon_delta = math.degrees(best_x / (EARTH_RADIUS_M * cos_lat0))
    nearest_lon = (lon + nearest_lon_delta + 540.0) % 360.0 - 180.0
    return RouteProjection(
        distance_m=best_distance,
        segment_index=best_segment,
        nearest_lat=nearest_lat,
        nearest_lon=nearest_lon,
    )
