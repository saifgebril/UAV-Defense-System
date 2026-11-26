from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from course_monitor.config import (
    AppConfig,
    MapConfig,
    StatusConfig,
    TelemetryConfig,
    ThresholdConfig,
    TrackConfig,
)
from course_monitor.models import Course, Waypoint


class FakeClock:
    def __init__(self) -> None:
        self.monotonic_value = 1000.0
        self.wall_value = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    def monotonic(self) -> float:
        return self.monotonic_value

    def wall(self) -> datetime:
        return self.wall_value

    def advance(self, seconds: float) -> None:
        self.monotonic_value += seconds
        self.wall_value += timedelta(seconds=seconds)


class FakeMessage:
    def __init__(self, msg_type: str, *, _sysid: int = 1, _compid: int = 1, **fields) -> None:
        self._msg_type = msg_type
        self._sysid = _sysid
        self._compid = _compid
        for key, value in fields.items():
            setattr(self, key, value)

    def get_type(self) -> str:
        return self._msg_type

    def get_srcSystem(self) -> int:
        return self._sysid

    def get_srcComponent(self) -> int:
        return self._compid


def straight_course() -> Course:
    return Course(
        name="equator test course",
        waypoints=(
            Waypoint(lat=0.0, lon=0.0, name="A"),
            Waypoint(lat=0.0, lon=0.01, name="B"),
        ),
    )


def make_config(
    tmp_path: Path,
    *,
    course: Course | None = None,
    threshold_m: float = 30.0,
    hysteresis_m: float = 2.0,
    stale_after_s: float = 5.0,
    min_fix_type: int = 3,
    system_id: int | None = 1,
    min_spacing_m: float = 0.5,
    map_refresh_s: float = 3600.0,
) -> AppConfig:
    return AppConfig(
        telemetry=TelemetryConfig(
            connection="udpin:0.0.0.0:0",
            system_id=system_id,
            stale_after_s=stale_after_s,
            min_fix_type=min_fix_type,
        ),
        thresholds=ThresholdConfig(
            cross_track_m=threshold_m,
            hysteresis_m=hysteresis_m,
            alert_repeat_s=30.0,
            alert_on_stale=True,
            alert_on_invalid_fix=True,
        ),
        track=TrackConfig(max_points=100, min_spacing_m=min_spacing_m),
        map=MapConfig(
            output=tmp_path / "course_map.html",
            refresh_s=map_refresh_s,
            auto_open=False,
            tiles=None,
            zoom_start=16,
        ),
        status=StatusConfig(interval_s=3600.0),
        course=course or straight_course(),
        config_path=tmp_path / "monitor.yaml",
    )


def north_offset_lat(meters: float) -> float:
    return meters / 111194.92664455873


def gps_raw(
    lat: float,
    lon: float,
    *,
    fix_type: int = 3,
    satellites: int = 12,
    eph_cm: int = 120,
    epv_cm: int = 180,
    vel_cms: int = 800,
    cog_cdeg: int = 0,
    alt_mm: int = 50000,
    sysid: int = 1,
    compid: int = 1,
) -> FakeMessage:
    return FakeMessage(
        "GPS_RAW_INT",
        _sysid=sysid,
        _compid=compid,
        lat=int(round(lat * 1e7)),
        lon=int(round(lon * 1e7)),
        alt=alt_mm,
        eph=eph_cm,
        epv=epv_cm,
        vel=vel_cms,
        cog=cog_cdeg,
        fix_type=fix_type,
        satellites_visible=satellites,
    )


def global_position(
    lat: float,
    lon: float,
    *,
    vx_cms: int = 800,
    vy_cms: int = 0,
    hdg_cdeg: int = 0,
    alt_mm: int = 50000,
    relative_alt_mm: int = 30000,
    sysid: int = 1,
    compid: int = 1,
) -> FakeMessage:
    return FakeMessage(
        "GLOBAL_POSITION_INT",
        _sysid=sysid,
        _compid=compid,
        lat=int(round(lat * 1e7)),
        lon=int(round(lon * 1e7)),
        alt=alt_mm,
        relative_alt=relative_alt_mm,
        vx=vx_cms,
        vy=vy_cms,
        vz=0,
        hdg=hdg_cdeg,
    )


def vfr_hud(groundspeed_mps: float, *, heading: int = 0, sysid: int = 1, compid: int = 1) -> FakeMessage:
    return FakeMessage(
        "VFR_HUD",
        _sysid=sysid,
        _compid=compid,
        airspeed=groundspeed_mps,
        groundspeed=groundspeed_mps,
        alt=50.0,
        climb=0.0,
        heading=heading,
        throttle=50,
    )


def heartbeat(*, base_mode: int = 128, sysid: int = 1, compid: int = 1) -> FakeMessage:
    return FakeMessage(
        "HEARTBEAT",
        _sysid=sysid,
        _compid=compid,
        type=2,
        autopilot=3,
        base_mode=base_mode,
        custom_mode=0,
        system_status=4,
    )


def feed(monitor, lat: float, lon: float, *, fix_type: int = 3, sysid: int = 1, compid: int = 1) -> None:
    monitor.ingest(gps_raw(lat, lon, fix_type=fix_type, sysid=sysid, compid=compid))
    monitor.ingest(global_position(lat, lon, sysid=sysid, compid=compid))
    monitor.ingest(vfr_hud(8.0, sysid=sysid, compid=compid))
