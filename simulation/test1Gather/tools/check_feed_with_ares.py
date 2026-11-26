#!/usr/bin/env python3
"""Run the ARES anomaly detector over a telemetry feed written by the course monitor.

This proves the monitor's feed (``telemetry_feed_*.jsonl``) can be consumed by
``ares_anomaly_detector`` unchanged, and lets you try an attack on a recorded flight
without touching the recording.

    python tools/check_feed_with_ares.py \\
        --feed results/vm/logs/telemetry_feed_20261125_120000.jsonl \\
        --ares-src /path/to/ares_anomaly_detector/src \\
        [--gps-jump 140 155 --jump-lat 0.001 --jump-lon 0.0008]

``--gps-jump START END`` adds a constant offset to the *raw GPS* position (not the fused
position) between START and END seconds of flight time (``relative_time_sec``).

Exit code 0 = no alert on a clean feed / at least one alert when a jump was injected;
1 otherwise. Nothing is sent to any aircraft.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", required=True, help="telemetry_feed_*.jsonl written by the course monitor")
    parser.add_argument("--ares-src", required=True, help="path to ares_anomaly_detector/src")
    parser.add_argument("--vehicle-type", default="plane", help="threshold profile to load (thresholds/<type>.yaml)")
    parser.add_argument("--gps-jump", nargs=2, type=float, metavar=("START", "END"))
    parser.add_argument("--jump-lat", type=float, default=0.001, help="degrees added to raw_lat (default 0.001 ~ 111 m)")
    parser.add_argument("--jump-lon", type=float, default=0.0008, help="degrees added to raw_lon (default 0.0008 ~ 73 m)")
    args = parser.parse_args(argv)

    src = Path(args.ares_src).expanduser().resolve()
    if not (src / "detection.py").is_file():
        print(f"detection.py not found in {src}", file=sys.stderr)
        return 2
    sys.path.insert(0, str(src))
    from detection import AnomalyDetector  # type: ignore[import-not-found]

    records = [json.loads(line) for line in Path(args.feed).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not records:
        print("feed is empty", file=sys.stderr)
        return 2

    detector = AnomalyDetector(vehicle_type=args.vehicle_type)
    triggered: list[tuple[str, float, str]] = []
    for record in records:
        row = dict(record)
        if args.gps_jump and args.gps_jump[0] <= row["relative_time_sec"] <= args.gps_jump[1]:
            row["raw_lat"] += args.jump_lat
            row["raw_lon"] += args.jump_lon
        for alert in detector.process_frame(row):
            if alert.state == "TRIGGERED":
                triggered.append((alert.rule_id, alert.flight_time_s, alert.severity))

    span = records[-1]["relative_time_sec"] - records[0]["relative_time_sec"]
    print(f"{len(records)} records, {span:.1f} s of flight, vehicle {records[0].get('vehicle_type')}")
    if args.gps_jump:
        print(f"injected raw-GPS jump between {args.gps_jump[0]:g} s and {args.gps_jump[1]:g} s")
    if not triggered:
        print("detector: no alerts")
    for rule, when, severity in triggered:
        print(f"detector: TRIGGERED {rule} at {when:.2f} s ({severity})")

    if args.gps_jump:
        return 0 if triggered else 1
    return 0 if not triggered else 1


if __name__ == "__main__":
    sys.exit(main())
