"""UAV-ARES unified entry point.

Starts the ground system in one command:
  * the telemetry pipeline (reads the course monitor's feed files, runs the detector and
    mission-impact modules when they are available),
  * the API (HTTP and WebSocket) on one port,
  * the operator dashboard, served by the same backend at /ui/.

Usage (from this folder):
  python main.py                       # live mode uses the feed in results/vm/logs
  python main.py --provenance live     # label incidents as live data
  python main.py --feed-dir <folder>   # point at another feed folder (e.g. a replay run)

Open the dashboard at  http://127.0.0.1:8000/ui/?mode=live

Safety: this program only reads telemetry and records operator actions. It never sends a
command to the aircraft. The only thing it can send is the optional liveness heartbeat (--beacon) to the agent. Operator actions are advisory records, not flight commands.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import uvicorn  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from ares_backend.__main__ import apply_overrides  # noqa: E402
from ares_backend.app import create_app  # noqa: E402
from ares_backend.config import load_config  # noqa: E402
from ares_backend.gui_api import GuiAdapter, OperatorLog, system_status  # noqa: E402
from ares_backend.pipeline import Pipeline  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="UAV-ARES ground system (backend + dashboard)")
    p.add_argument("--config", default=str(ROOT / "configs" / "backend.yaml"))
    p.add_argument("--feed-dir", help="folder the course monitor writes to")
    p.add_argument("--mission", help="mission file (.waypoints or course YAML)")
    p.add_argument("--no-detector", action="store_true", help="do not run the anomaly detector")
    p.add_argument("--no-ml", action="store_true", help="do not run the ML anomaly detector")
    p.add_argument("--detector-src", help="folder with detection.py (the detector's source)")
    p.add_argument("--impact-src", help="folder with the mission_impact package")
    p.add_argument("--beacon", action="store_true", help="enable the ground liveness beacon (needs beacon.target in the config)")
    p.add_argument("--host", help="API bind address (default from config)")
    p.add_argument("--port", type=int, help="API port (default from config)")
    p.add_argument("--vehicle-id", default="UAV-01")
    p.add_argument("--provenance", default="demo", choices=["demo", "live", "simulated-red-team"],
                   help="label shown on incidents: where the data comes from")
    p.add_argument("--log-level", default="info")
    return p.parse_args(argv)


def build(args: argparse.Namespace):
    config = apply_overrides(load_config(args.config), args)
    pipe = Pipeline(config)
    ops = OperatorLog(ROOT / "results" / "ops" / "operator_actions.jsonl")
    adapter = GuiAdapter(pipe, ops, vehicle_id=args.vehicle_id, provenance=args.provenance,
                         mission_file=config.mission_file)
    app = create_app(config, pipe, gui_adapter=adapter)
    app.mount("/ui", StaticFiles(directory=ROOT / "gui", html=True), name="dashboard")
    return app, config


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    app, config = build(args)
    print(f"UAV-ARES ground system starting on http://{config.api.host}:{config.api.port}")
    print(f"  dashboard : http://127.0.0.1:{config.api.port}/ui/?mode=live")
    print(f"  status    : http://127.0.0.1:{config.api.port}/   (backend status page)")
    print(f"  feed dir  : {config.feed_dir}")
    # What actually loaded, not just what is configured (audit B-01: a failed load used to print "enabled").
    status = system_status(app.state.pipeline.status())
    for key, label in (("detector", "detector      "), ("ml", "ML model      "), ("mission_impact", "mission impact")):
        mod = status["modules"][key]
        state = "LOADED" if mod["loaded"] else ("off" if not mod["enabled"] else f"NOT LOADED ({mod['error']})")
        print(f"  {label}: {state}")
    for warning in status["warnings"]:
        print(f"  WARNING: {warning}")
    print("  read-only: no commands are sent to the aircraft"
          + (f" (liveness heartbeat to {config.beacon.target})" if config.beacon.enabled else ""))
    uvicorn.run(app, host=config.api.host, port=config.api.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
