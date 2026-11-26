from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class MonitorStatus(str, Enum):
    NO_DATA = "NO_DATA"
    INVALID_FIX = "INVALID_FIX"
    STALE = "STALE"
    OK = "OK"


FIX_TYPE_LABELS = {
    0: "NO_GPS",
    1: "NO_FIX",
    2: "2D",
    3: "3D",
    4: "DGPS",
    5: "RTK_FLOAT",
    6: "RTK_FIXED",
    7: "STATIC",
    8: "PPP",
}

MIN_FIX_TYPE_LABELS = {
    2: "2D or better",
    3: "3D or better",
    4: "DGPS or better",
    5: "RTK float or better",
    6: "RTK fixed",
}


# MAV_TYPE -> coarse vehicle class used by thresholds and the dashboard.
_MAV_TYPE_CLASS = {
    1: "plane",
    2: "copter", 3: "copter", 4: "copter", 13: "copter", 14: "copter", 15: "copter",
    10: "rover", 11: "boat", 12: "sub",
    19: "vtol", 20: "vtol", 21: "vtol", 22: "vtol", 23: "vtol", 24: "vtol", 25: "vtol",
}
MAV_TYPE_GCS = 6
MAV_AUTOPILOT_INVALID = 8


def vehicle_class(mav_type: int | None) -> str | None:
    if mav_type is None:
        return None
    return _MAV_TYPE_CLASS.get(int(mav_type), f"type_{int(mav_type)}")


def fix_label(fix_type: int | None) -> str:
    if fix_type is None:
        return "UNKNOWN"
    return FIX_TYPE_LABELS.get(int(fix_type), f"TYPE_{int(fix_type)}")


@dataclass(frozen=True)
class Waypoint:
    lat: float
    lon: float
    name: str = ""


@dataclass(frozen=True)
class Course:
    waypoints: tuple[Waypoint, ...]
    name: str = ""

    @property
    def segments(self) -> tuple[tuple[Waypoint, Waypoint], ...]:
        return tuple(zip(self.waypoints, self.waypoints[1:]))


@dataclass(frozen=True)
class TelemetryUpdate:
    msg_type: str
    lat: float | None = None
    lon: float | None = None
    altitude_m: float | None = None
    relative_altitude_m: float | None = None
    ground_speed_mps: float | None = None
    course_over_ground_deg: float | None = None
    fix_type: int | None = None
    satellites: int | None = None
    eph_m: float | None = None
    epv_m: float | None = None
    mode: str | None = None
    armed: bool | None = None
    time_boot_ms: int | None = None
    vehicle_type: str | None = None


@dataclass(frozen=True)
class TrackPoint:
    lat: float
    lon: float
    timestamp_utc: datetime
    segment: int = 0


@dataclass(frozen=True)
class RouteProjection:
    distance_m: float
    segment_index: int
    nearest_lat: float
    nearest_lon: float


@dataclass(frozen=True)
class MonitorView:
    status: MonitorStatus
    status_detail: str
    lat: float | None
    lon: float | None
    relative_altitude_m: float | None
    ground_speed_mps: float | None
    course_over_ground_deg: float | None
    fix_type: int | None
    fix_label: str
    satellites: int | None
    eph_m: float | None
    epv_m: float | None
    last_update_utc: datetime | None
    age_s: float | None
    cross_track_m: float | None
    threshold_m: float
    hysteresis_m: float
    projection: RouteProjection | None
    alert_active: bool
    alert_text: str | None
    track: tuple[TrackPoint, ...]
    last_known: TrackPoint | None
    mode: str | None
    armed: bool | None
    timestamp_utc: datetime
    # Appended later (defaults keep older constructors working).
    time_boot_ms: int | None = None
    vehicle_type: str | None = None
    altitude_msl_m: float | None = None
    cog_source: str | None = None
