"""One-command demo on a single machine: replay a recording through the whole chain.

    PYTHONPATH=src python -m ares_backend.demo --tlog flight.tlog [--mission m.waypoints]
        [--speed 1] [--gps-jump 140 155] [--port 8000]

recording --> course monitor (replay) --> feed + alerts --> backend (detector, mission impact)
          --> API + dashboard on http://localhost:8000

* Without ``--mission`` a course is derived from the recording itself (a stop-gap; use the
  mission file of the real flight when you have it).
* ``--gps-jump START END`` adds an offset to the *raw GPS* messages START..END seconds into
  the recording (not to the fused position), as a GPS spoofing attack would. It goes through
  the whole chain, so use it to rehearse the "GPS-jump flight" before the real recording exists.
* Read-only: nothing is sent to an aircraft.
"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .config import ApiConfig, BackendConfig, DetectorConfig, ImpactConfig, PipelineConfig

ROOT = Path(__file__).resolve().parents[2]          # the UAV-ARES project folder
MONITOR_SRC = ROOT / "src"                           # course_monitor package lives in src/
MONITOR_EXAMPLES = ROOT / "examples"                 # monitor.vm.yaml and demo_course.waypoints
MONITOR_TOOLS = ROOT / "tools"                       # course_from_tlog.py


def _monitor_imports():
    """Import the course monitor package from the unified project layout."""
    for folder in (MONITOR_SRC, MONITOR_TOOLS):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
    from course_monitor.config import load_config
    from course_monitor.monitor import CourseMonitor
    from course_monitor.sources import ReplaySource

    return load_config, CourseMonitor, ReplaySource


def make_jumping_source(replay_cls):
    class JumpingReplaySource(replay_cls):
        """ReplaySource that shifts the raw GPS position inside a time window."""

        def __init__(self, *args: Any, jump: tuple[float, float] | None = None,
                     d_lat: float = 0.001, d_lon: float = 0.0008, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.jump = jump
            self._d_lat = int(round(d_lat * 1e7))
            self._d_lon = int(round(d_lon * 1e7))
            self.jumped_messages = 0

        def recv(self, timeout: float = 0.5):
            message = super().recv(timeout)
            if message is not None and self.jump and message.get_type() == "GPS_RAW_INT":
                if self.jump[0] <= self.clock() <= self.jump[1]:
                    message.lat += self._d_lat
                    message.lon += self._d_lon
                    self.jumped_messages += 1
            return message

    return JumpingReplaySource


@dataclass
class DemoHandle:
    config: BackendConfig
    thread: threading.Thread
    source: Any
    mission_file: Path
    out_dir: Path

    @property
    def replay_finished(self) -> bool:
        return not self.thread.is_alive()


def start_replay(
    tlog: Path,
    *,
    out_dir: Path,
    mission: Path | None = None,
    speed: float | None = 1.0,
    gps_jump: tuple[float, float] | None = None,
    jump_lat: float = 0.001,
    jump_lon: float = 0.0008,
    detector_src: Path | None = None,
    impact_src: Path | None = None,
    api: ApiConfig | None = None,
) -> DemoHandle:
    """Start the course monitor replaying ``tlog`` in a thread and return the backend config."""
    load_config, CourseMonitor, ReplaySource = _monitor_imports()
    import course_from_tlog  # tools/course_from_tlog.py

    out_dir.mkdir(parents=True, exist_ok=True)
    logs = out_dir / "logs"
    if mission is None:
        mission = out_dir / "mission_from_recording.waypoints"
        positions = course_from_tlog.read_positions(tlog)
        course, tolerance = course_from_tlog.build_course(positions)
        course_from_tlog.write_waypoints(course, mission)
        logging.getLogger("ares_backend").warning(
            "No --mission given: derived a %d-point course from the recording (tolerance %.0f m)",
            len(course), tolerance)

    monitor_config = load_config(MONITOR_EXAMPLES / "monitor.vm.yaml", course_override=mission)
    monitor_config = replace(
        monitor_config,
        telemetry=replace(monitor_config.telemetry, log_dir=logs.resolve()),
        map=replace(monitor_config.map, output=(out_dir / "map" / "course_map.html").resolve(),
                    auto_open=False, refresh_s=5.0),
    )
    source_cls = make_jumping_source(ReplaySource)
    source = source_cls(tlog, speed=speed, jump=gps_jump, d_lat=jump_lat, d_lon=jump_lon)
    monitor = CourseMonitor(monitor_config, clock=source.clock, wall_clock=source.wall_clock)
    thread = threading.Thread(target=monitor.run_source, args=(source,), name="course-monitor-replay", daemon=True)
    thread.start()

    config = BackendConfig(
        feed_dir=logs.resolve(),
        mission_file=mission.resolve(),
        detector=DetectorConfig(src_path=(detector_src or ROOT / "vendor" / "ares_anomaly_detector" / "src")),
        mission_impact=ImpactConfig(src_path=(impact_src or ROOT / "vendor" / "mission_impact" / "src" / "shared")),
        api=api or ApiConfig(),
        pipeline=PipelineConfig(),
    )
    return DemoHandle(config=config, thread=thread, source=source, mission_file=mission.resolve(), out_dir=out_dir)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ares_backend.demo", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tlog", required=True, help="MAVLink .tlog recording to replay")
    parser.add_argument("--mission", help=".waypoints or course YAML (default: derived from the recording)")
    parser.add_argument("--speed", default="1", help="1 = real time, 5 = five times faster, max = as fast as possible")
    parser.add_argument("--gps-jump", nargs=2, type=float, metavar=("START", "END"),
                        help="shift the raw GPS between START and END seconds of the recording")
    parser.add_argument("--jump-lat", type=float, default=0.001, help="degrees added to raw latitude (~111 m)")
    parser.add_argument("--jump-lon", type=float, default=0.0008, help="degrees added to raw longitude (~73 m)")
    parser.add_argument("--detector-src", help="folder with detection.py (default: vendor/ares_anomaly_detector/src)")
    parser.add_argument("--impact-src", help="folder with the mission_impact package (default: vendor/mission_impact/src/shared)")
    parser.add_argument("--out", help="output folder (default: results/demo/<time>)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (use 0.0.0.0 only on a trusted network)")
    parser.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("ares_backend").setLevel(logging.INFO)
    speed = None if str(args.speed).lower() in {"max", "fast", "0"} else float(args.speed)
    tlog = Path(args.tlog).expanduser().resolve()
    if not tlog.is_file():
        print(f"recording not found: {tlog}", file=sys.stderr)
        return 2
    out_dir = Path(args.out).expanduser().resolve() if args.out else ROOT / "results" / "demo" / time.strftime("%Y%m%d_%H%M%S")
    handle = start_replay(
        tlog, out_dir=out_dir,
        mission=Path(args.mission).expanduser().resolve() if args.mission else None,
        speed=speed, gps_jump=tuple(args.gps_jump) if args.gps_jump else None,
        jump_lat=args.jump_lat, jump_lon=args.jump_lon,
        detector_src=Path(args.detector_src).expanduser().resolve() if args.detector_src else None,
        impact_src=Path(args.impact_src).expanduser().resolve() if args.impact_src else None,
        api=ApiConfig(host=args.host, port=args.port, cors_origins=()),
    )
    import uvicorn

    from .app import create_app

    print(f"ARES demo (read-only): replaying {tlog.name}, output in {out_dir}")
    print(f"Dashboard: http://localhost:{args.port}/   API docs: http://localhost:{args.port}/docs")
    uvicorn.run(create_app(handle.config), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
