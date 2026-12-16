import math

R = 6371008.8  # same as course_monitor/geo.py
_DIRS = ["NORTH", "NORTHEAST", "EAST", "SOUTHEAST", "SOUTH", "SOUTHWEST", "WEST", "NORTHWEST"]


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def compass(lat1, lon1, lat2, lon2):
    """Compass word of point 2 as seen from point 1."""
    y = math.sin(math.radians(lon2 - lon1)) * math.cos(math.radians(lat2))
    x = math.cos(math.radians(lat1)) * math.sin(math.radians(lat2)) - \
        math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(math.radians(lon2 - lon1))
    return _DIRS[round((math.degrees(math.atan2(y, x)) % 360) / 45) % 8]


def _xy(lat, lon, lat0):
    return math.radians(lon) * R * math.cos(math.radians(lat0)), math.radians(lat) * R


def distance_to_segment_m(lat, lon, a, b):
    """Distance from point to segment a-b (local flat approximation, fine for km scale)."""
    px, py = _xy(lat, lon, lat)
    ax, ay = _xy(a.lat, a.lon, lat)
    bx, by = _xy(b.lat, b.lon, lat)
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def nearest_waypoint(lat, lon, wps):
    wp = min(wps, key=lambda w: haversine_m(lat, lon, w.lat, w.lon))
    return wp, haversine_m(lat, lon, wp.lat, wp.lon)


def current_leg(lat, lon, wps):
    """Return (from_wp, to_wp, off_route_m) for the leg closest to the point."""
    if len(wps) < 2:
        return wps[0], wps[0], haversine_m(lat, lon, wps[0].lat, wps[0].lon)
    best = min(range(len(wps) - 1), key=lambda i: distance_to_segment_m(lat, lon, wps[i], wps[i + 1]))
    return wps[best], wps[best + 1], distance_to_segment_m(lat, lon, wps[best], wps[best + 1])
