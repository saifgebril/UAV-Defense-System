#!/usr/bin/env python3
"""Make a ``.waypoints`` course from the path a recorded flight actually flew.

A stop-gap for recordings that have no mission file: the course follows the recording
(simplified with Douglas-Peucker), so a replay of that same flight stays on its course. The real
demo should use the mission file that was uploaded for the flight.

    python tools/course_from_tlog.py flight.tlog -o flight.waypoints [--tolerance-m 10]
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

EARTH_M_PER_DEG = 111194.92664455873


def _project(points, lat0):
    k = math.cos(math.radians(lat0))
    return [((lon * k) * EARTH_M_PER_DEG, lat * EARTH_M_PER_DEG) for lat, lon, _ in points]


def simplify(xy: list[tuple[float, float]], tolerance_m: float) -> list[int]:
    """Indices kept by Douglas-Peucker (iterative, endpoints always kept)."""
    n = len(xy)
    if n <= 2:
        return list(range(n))
    keep = {0, n - 1}
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = xy[first]
        bx, by = xy[last]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        worst, worst_i = -1.0, -1
        for i in range(first + 1, last):
            px, py = xy[i]
            if length == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (length * length)))
                d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d > worst:
                worst, worst_i = d, i
        if worst > tolerance_m:
            keep.add(worst_i)
            stack.append((first, worst_i))
            stack.append((worst_i, last))
    return sorted(keep)


def read_positions(tlog: Path, sysid: int | None = 1) -> list[tuple[float, float, float]]:
    from pymavlink import mavutil

    log = mavutil.mavlogfile(str(tlog))
    out: list[tuple[float, float, float]] = []
    while True:
        msg = log.recv_match(blocking=False, type=["GLOBAL_POSITION_INT"])
        if msg is None:
            break
        if sysid is not None and msg.get_srcSystem() != sysid:
            continue
        lat, lon = msg.lat / 1e7, msg.lon / 1e7
        if lat == 0.0 and lon == 0.0:
            continue
        out.append((lat, lon, msg.relative_alt / 1000.0))
    return out


def build_course(positions, tolerance_m: float = 10.0, max_points: int = 60):
    if len(positions) < 2:
        raise ValueError("the recording has fewer than two valid positions")
    xy = _project(positions, positions[0][0])
    tol = tolerance_m
    keep = simplify(xy, tol)
    while len(keep) > max_points:  # widen the tolerance until the course is short enough
        tol *= 1.5
        keep = simplify(xy, tol)
    return [positions[i] for i in keep], tol


def write_waypoints(course, path: Path) -> None:
    lines = ["QGC WPL 110"]
    for seq, (lat, lon, alt) in enumerate(course):
        # seq 0 is HOME; the others are plain WAYPOINT commands (16), relative altitude frame (3)
        lines.append("\t".join(str(x) for x in (
            seq, 1 if seq == 0 else 0, 0 if seq == 0 else 3, 16, 0, 0, 0, 0,
            f"{lat:.7f}", f"{lon:.7f}", f"{0.0 if seq == 0 else max(alt, 0.0):.1f}", 1)))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tlog")
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--tolerance-m", type=float, default=10.0, help="maximum distance between flight path and course")
    parser.add_argument("--max-points", type=int, default=60)
    parser.add_argument("--sysid", type=int, default=1, help="vehicle system id (0 = any)")
    args = parser.parse_args(argv)
    try:
        positions = read_positions(Path(args.tlog), args.sysid or None)
        course, tol = build_course(positions, args.tolerance_m, args.max_points)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    write_waypoints(course, Path(args.output))
    print(f"{len(positions)} positions -> {len(course)} waypoints (tolerance {tol:.1f} m) -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
