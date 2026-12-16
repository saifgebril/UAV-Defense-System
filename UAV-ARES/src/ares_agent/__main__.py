"""python -m ares_agent --config configs/agent.yaml [--endpoint udpin:127.0.0.1:14553] [--live | --dry-run]

Dry-run is the default: decisions are logged and nothing is sent. --live really sends the mode change (SITL only).
"""
from __future__ import annotations

import argparse
import signal
import sys

from .agent import Agent
from .beacon import BeaconListener
from .config import ConfigError, load_config
from .detectors import Detectors
from .link import MavlinkLink


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="ares_agent", description="ARES onboard safe-mode agent (SITL only)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--endpoint", default=None, help="MAVLink endpoint, e.g. udpin:127.0.0.1:14553")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="decide and log, send nothing (the default)")
    mode.add_argument("--live", action="store_true", help="really send the mode change to the SITL aircraft")
    return ap.parse_args(argv)


def config_from_args(a: argparse.Namespace):
    dry_run = False if a.live else (True if a.dry_run else None)
    return load_config(a.config, endpoint=a.endpoint, dry_run=dry_run)


def main(argv=None) -> int:
    a = parse_args(argv)
    try:
        cfg = config_from_args(a)
        detectors = Detectors.load(cfg)
        if cfg.ml.enabled and cfg.ml.model_file and detectors.ml is None:
            note = next((n for n in detectors.notes if "ML detector NOT loaded" in n), "ML model not loaded")
            print(f"config error: ml.model_file is set but the model could not be loaded ({note}). "
                  "Train it once with `python -m ares_ml.train` and copy the same file to both machines, "
                  "or set ml.enabled: false to run with the rule detector only.", file=sys.stderr)
            return 2
        link = MavlinkLink(cfg)
    except (ConfigError, RuntimeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    beacon = BeaconListener(cfg.link.beacon_endpoint, cfg.link.beacon_sysid) if cfg.link.beacon_endpoint else None
    agent = Agent(cfg, link, detectors, beacon=beacon)
    stop = {"v": False}
    signal.signal(signal.SIGINT, lambda *_: stop.update(v=True))
    signal.signal(signal.SIGTERM, lambda *_: stop.update(v=True))
    state = "dry-run: decisions are logged, nothing is sent" if cfg.dry_run else "LIVE: mode changes WILL be sent to the SITL aircraft"
    print(f"ares_agent listening on {cfg.endpoint} [{state}] logs={cfg.path(cfg.log_dir)}")
    try:
        agent.run(stop=lambda: stop["v"])
    finally:
        agent.log.emit("stopped", agent.clock())
        agent.log.close()
        link.close()
        if beacon is not None:
            beacon.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
