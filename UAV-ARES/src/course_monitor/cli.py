from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

from .config import ConfigError, load_config
from .monitor import CourseMonitor
from .sources import ReplaySource, SourceError


def _positive_level(value: str) -> str:
    level = value.upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise argparse.ArgumentTypeError("log level must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
    return level


def _speed(value: str) -> float | None:
    if value.lower() in {"max", "fast", "0"}:
        return None
    try:
        speed = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("speed must be a positive number or 'max'") from None
    if not speed > 0:
        raise argparse.ArgumentTypeError("speed must be a positive number or 'max'")
    return speed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="course_monitor",
        description="Read-only GPS course monitor for ArduPilot MAVLink telemetry.",
    )
    parser.add_argument("--config", required=True, help="YAML or JSON configuration file")
    parser.add_argument("--course", help="override the course YAML/JSON file")
    parser.add_argument("--connection", help="override telemetry.connection")
    parser.add_argument("--map-output", help="override map.output (relative to the current directory)")
    parser.add_argument(
        "--replay",
        metavar="TLOG",
        help="replay a saved MAVLink .tlog instead of listening on the network",
    )
    parser.add_argument(
        "--speed",
        type=_speed,
        default=1.0,
        help="replay speed: 1 = real time, 5 = five times faster, 'max' = as fast as possible",
    )
    parser.add_argument("--no-open", action="store_true", help="do not open the map in a browser")
    parser.add_argument("--log-level", type=_positive_level, default="INFO")
    return parser


def configure_logging(level: str) -> None:
    formatter = logging.Formatter(
        "%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    formatter.converter = time.gmtime
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.log_level)
    log = logging.getLogger("course_monitor")

    try:
        config = load_config(args.config, course_override=args.course)
    except ConfigError as exc:
        log.error("Configuration error: %s", exc)
        return 2

    if args.connection:
        config = replace(config, telemetry=replace(config.telemetry, connection=args.connection))
    if args.map_output:
        config = replace(
            config,
            map=replace(config.map, output=Path(args.map_output).expanduser().resolve()),
        )
    if args.no_open:
        config = replace(config, map=replace(config.map, auto_open=False))

    try:
        if args.replay:
            source = ReplaySource(args.replay, speed=args.speed)
            log.info("Replaying %s (speed %s)", args.replay, "max" if args.speed is None else f"x{args.speed:g}")
            monitor = CourseMonitor(config, clock=source.clock, wall_clock=source.wall_clock)
            monitor.run_source(source)
        else:
            CourseMonitor(config).run()
    except SourceError as exc:
        log.error("%s", exc)
        return 1
    except Exception:
        log.exception("Course monitor stopped because of an unexpected error")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
