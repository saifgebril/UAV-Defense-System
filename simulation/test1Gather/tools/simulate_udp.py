from __future__ import annotations

import argparse
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from course_monitor.config import load_course
from course_monitor.geo import destination_point, haversine_m, initial_bearing_deg
from course_monitor.models import Course


@dataclass(frozen=True)
class Phase:
    name: str
    duration_s: float
    lateral_offset_m: float = 0.0
    silent: bool = False
    invalid_fix: bool = False


class RouteWalker:
    def __init__(self, course: Course) -> None:
        self.segments: list[tuple[float, float, float, float, float]] = []
        total = 0.0
        for start, end in course.segments:
            length = haversine_m(start.lat, start.lon, end.lat, end.lon)
            if length <= 0.0:
                continue
            bearing = initial_bearing_deg(start.lat, start.lon, end.lat, end.lon)
            self.segments.append((start.lat, start.lon, end.lat, end.lon, length))
            total += length
        if not self.segments:
            raise ValueError("course has no usable segments")
        self.total_length_m = total

    def point_at(self, distance_m: float) -> tuple[float, float, float]:
        distance = distance_m % self.total_length_m
        for lat1, lon1, lat2, lon2, length in self.segments:
            if distance <= length:
                fraction = distance / length
                lat = lat1 + (lat2 - lat1) * fraction
                lon = lon1 + (lon2 - lon1) * fraction
                bearing = initial_bearing_deg(lat1, lon1, lat2, lon2)
                return lat, lon, bearing
            distance -= length
        lat1, lon1, lat2, lon2, _ = self.segments[-1]
        return lat2, lon2, initial_bearing_deg(lat1, lon1, lat2, lon2)


def build_phases(scenario: str, duration_s: float, deviation_m: float) -> list[Phase]:
    if scenario == "all":
        return [
            Phase("normal", 6.0),
            Phase("deviation", 8.0, lateral_offset_m=deviation_m),
            Phase("normal", 6.0),
            Phase("stale", 7.0, silent=True),
            Phase("invalid fix", 5.0, invalid_fix=True),
            Phase("normal", 5.0),
        ]
    if scenario == "normal":
        return [Phase("normal", duration_s)]
    if scenario == "deviation":
        return [Phase("deviation", duration_s, lateral_offset_m=deviation_m)]
    if scenario == "stale":
        return [Phase("stale", duration_s, silent=True)]
    if scenario == "invalid":
        return [Phase("invalid fix", duration_s, invalid_fix=True)]
    raise ValueError(f"unknown scenario: {scenario}")


def _send_heartbeat(mav, armed: bool, vehicle: str = "copter") -> None:
    from pymavlink import mavutil

    base_mode = mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED if armed else 0
    mav_type = (
        mavutil.mavlink.MAV_TYPE_FIXED_WING if vehicle == "plane" else mavutil.mavlink.MAV_TYPE_QUADROTOR
    )
    mav.mav.heartbeat_send(
        mav_type,
        mavutil.mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA,
        base_mode,
        0,
        mavutil.mavlink.MAV_STATE_ACTIVE,
    )


def _send_telemetry(
    mav,
    lat: float,
    lon: float,
    bearing_deg: float,
    speed_mps: float,
    invalid_fix: bool,
    boot_ms: int,
) -> None:
    lat_int = int(round(lat * 1e7))
    lon_int = int(round(lon * 1e7))
    altitude_mm = int(round(50.0 * 1000.0))
    relative_altitude_mm = int(round(30.0 * 1000.0))
    heading_cdeg = int(round(bearing_deg * 100.0)) % 36000
    north_mps = speed_mps * math.cos(math.radians(bearing_deg))
    east_mps = speed_mps * math.sin(math.radians(bearing_deg))
    vx_cms = int(round(north_mps * 100.0))
    vy_cms = int(round(east_mps * 100.0))
    fix_type = 1 if invalid_fix else 3
    satellites = 0 if invalid_fix else 12
    eph_cm = 9999 if invalid_fix else 120
    epv_cm = 9999 if invalid_fix else 180
    time_usec = int(time.time() * 1e6)

    mav.mav.global_position_int_send(
        boot_ms,
        lat_int,
        lon_int,
        altitude_mm,
        relative_altitude_mm,
        vx_cms,
        vy_cms,
        0,
        heading_cdeg,
    )
    mav.mav.gps_raw_int_send(
        time_usec,
        fix_type,
        lat_int,
        lon_int,
        altitude_mm,
        eph_cm,
        epv_cm,
        int(round(speed_mps * 100.0)),
        heading_cdeg,
        satellites,
    )
    mav.mav.vfr_hud_send(
        float(speed_mps),
        float(speed_mps),
        int(round(bearing_deg)) % 360,
        50,
        50.0,
        0.0,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="simulate_udp",
        description="Send safe synthetic ArduPilot MAVLink telemetry to a UDP course monitor.",
    )
    parser.add_argument("--target", default="udpout:127.0.0.1:14561")
    parser.add_argument("--course", default=str(PACKAGE_ROOT / "examples" / "course.yaml"))
    parser.add_argument(
        "--scenario",
        choices=("all", "normal", "deviation", "stale", "invalid"),
        default="all",
    )
    parser.add_argument("--duration", type=float, default=10.0, help="seconds per single scenario phase")
    parser.add_argument("--rate", type=float, default=5.0, help="messages per second")
    parser.add_argument("--speed", type=float, default=8.0, help="ground speed in m/s")
    parser.add_argument("--deviation-m", type=float, default=45.0)
    parser.add_argument("--system-id", type=int, default=2)
    parser.add_argument("--component-id", type=int, default=1)
    parser.add_argument(
        "--vehicle",
        choices=("copter", "plane"),
        default="copter",
        help="vehicle type announced in the heartbeat (the demo uses a plane)",
    )
    return parser


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def target_host(target: str) -> str | None:
    parts = target.split(":")
    if len(parts) == 3 and parts[0] in {"udp", "udpin", "udpout"}:
        return parts[1]
    if len(parts) == 2:
        return parts[0]
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.rate <= 0:
        print("rate must be positive", file=sys.stderr)
        return 2
    if args.speed <= 0:
        print("speed must be positive", file=sys.stderr)
        return 2
    if args.deviation_m <= 0:
        print("deviation-m must be positive", file=sys.stderr)
        return 2

    try:
        from pymavlink import mavutil
    except ImportError:
        print(
            "pymavlink is not installed; run: python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 2

    course = load_course(args.course)
    walker = RouteWalker(course)
    phases = build_phases(args.scenario, args.duration, args.deviation_m)
    print("Mode: DEVELOPMENT")
    print(f"Target: {args.target}")
    print(f"System ID: {args.system_id}")
    print(f"Component ID: {args.component_id}")
    print(f"Course: {course.name} ({len(course.waypoints)} waypoints, {walker.total_length_m:.0f} m)")
    for phase in phases:
        print(f"Phase: {phase.name} ({phase.duration_s:.1f} s)")

    host = target_host(args.target)
    if host is not None and host not in LOOPBACK_HOSTS:
        print(
            f"WARNING: target {args.target!r} is not loopback; "
            "synthetic telemetry may reach a network receiver",
            file=sys.stderr,
        )

    try:
        mav = mavutil.mavlink_connection(
            args.target,
            dialect="ardupilotmega",
            source_system=args.system_id,
            source_component=args.component_id,
        )
    except Exception as exc:
        print(f"could not open target {args.target!r}: {exc}", file=sys.stderr)
        return 1

    start = time.monotonic()
    last_tick = start
    distance_m = 0.0
    interval = 1.0 / args.rate
    try:
        for phase in phases:
            print(f"Starting phase: {phase.name}")
            phase_start = time.monotonic()
            while time.monotonic() - phase_start < phase.duration_s:
                iteration_start = time.monotonic()
                now = iteration_start
                dt = min(0.5, max(0.0, now - last_tick))
                last_tick = now
                if not phase.silent:
                    distance_m += args.speed * dt
                lat, lon, bearing = walker.point_at(distance_m)
                if phase.lateral_offset_m:
                    lat, lon = destination_point(lat, lon, bearing + 90.0, phase.lateral_offset_m)
                boot_ms = int((now - start) * 1000.0) & 0xFFFFFFFF
                _send_heartbeat(mav, armed=True, vehicle=args.vehicle)
                if not phase.silent:
                    _send_telemetry(
                        mav,
                        lat,
                        lon,
                        bearing,
                        args.speed,
                        phase.invalid_fix,
                        boot_ms,
                    )
                elapsed = time.monotonic() - iteration_start
                if elapsed < interval:
                    time.sleep(interval - elapsed)
    except KeyboardInterrupt:
        print("\nSimulator stopped by operator")
    finally:
        try:
            mav.close()
        except Exception:
            pass
    print("Simulation complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
