from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from pathlib import Path

from .config import ConfigError, load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ares_backend",
        description="ARES backend: feed -> detector -> mission impact -> API (read-only).",
    )
    parser.add_argument("--config", required=True, help="backend YAML file (see configs/backend.yaml)")
    parser.add_argument("--feed-dir", help="override feed_dir (the folder the course monitor writes to)")
    parser.add_argument("--mission", help="override mission_file (.waypoints or course YAML)")
    parser.add_argument("--detector-src", help="override detector.src_path (folder with detection.py)")
    parser.add_argument("--impact-src", help="override mission_impact.src_path (folder with mission_impact/)")
    parser.add_argument("--no-detector", action="store_true", help="do not run the anomaly detector")
    parser.add_argument("--no-ml", action="store_true", help="do not run the ML anomaly detector")
    parser.add_argument("--beacon", action="store_true", help="enable the ground liveness beacon (needs beacon.target in the config)")
    parser.add_argument("--host", help="override api.host")
    parser.add_argument("--port", type=int, help="override api.port")
    parser.add_argument("--log-level", default="INFO")
    return parser


def apply_overrides(config, args):
    if args.feed_dir:
        config = replace(config, feed_dir=Path(args.feed_dir).expanduser().resolve())
    if args.mission:
        config = replace(config, mission_file=Path(args.mission).expanduser().resolve())
    if args.detector_src:
        config = replace(config, detector=replace(config.detector, src_path=Path(args.detector_src).expanduser().resolve()))
    if args.impact_src:
        config = replace(config, mission_impact=replace(config.mission_impact, src_path=Path(args.impact_src).expanduser().resolve()))
    if args.no_detector:
        config = replace(config, detector=replace(config.detector, enabled=False))
    if getattr(args, "no_ml", False):
        config = replace(config, ml=replace(config.ml, enabled=False))
    if getattr(args, "beacon", False):
        if not config.beacon.target.startswith("udpout:"):
            raise ConfigError("--beacon needs beacon.target (udpout:HOST:PORT) in the config")
        config = replace(config, beacon=replace(config.beacon, enabled=True))
    if args.host or args.port:
        config = replace(config, api=replace(config.api, host=args.host or config.api.host, port=args.port or config.api.port))
    return config


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = apply_overrides(load_config(args.config), args)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    import uvicorn

    from .app import create_app

    logging.getLogger("ares_backend").info(
        "ARES backend (read-only) on http://%s:%s, reading %s", config.api.host, config.api.port, config.feed_dir)
    uvicorn.run(create_app(config), host=config.api.host, port=config.api.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
