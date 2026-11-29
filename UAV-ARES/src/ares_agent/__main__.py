"""python -m ares_agent --config configs/agent.yaml [--endpoint udpin:127.0.0.1:14553] [--dry-run]"""
from __future__ import annotations

import argparse
import signal
import sys

from .agent import Agent
from .config import ConfigError, load_config
from .link import MavlinkLink


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ares_agent", description="ARES onboard safe-mode agent (SITL only)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--endpoint", default=None, help="MAVLink endpoint, e.g. udpin:127.0.0.1:14553")
    ap.add_argument("--dry-run", action="store_true", default=None, help="decide and log, send nothing")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config, endpoint=a.endpoint, dry_run=True if a.dry_run else None)
        link = MavlinkLink(cfg)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    agent = Agent(cfg, link)
    stop = {"v": False}
    signal.signal(signal.SIGINT, lambda *_: stop.update(v=True))
    signal.signal(signal.SIGTERM, lambda *_: stop.update(v=True))
    print(f"ares_agent listening on {cfg.endpoint} dry_run={cfg.dry_run} logs={cfg.path(cfg.log_dir)}")
    try:
        agent.run(stop=lambda: stop["v"])
    finally:
        agent.log.emit("stopped", agent.clock())
        agent.log.close()
        link.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
