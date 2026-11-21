"""
ARES Disruptor - Anomaly Detection Baseline Validation
Streams nominal SITL telemetry to verify genuine zero false positives.
"""

import csv
import sys
import time
from pathlib import Path
from detection import AnomalyDetector

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"


def main():
    if not CSV_PATH.exists():
        print(f"[ERROR] Baseline CSV not found: {CSV_PATH}")
        sys.exit(1)

    print("=" * 70)
    print("ARES Disruptor - Anomaly Detection Baseline Validation")
    print(f"Target Telemetry: {CSV_PATH.name}")
    print("=" * 70)

    detector = AnomalyDetector()
    total_frames = 0
    generated_alerts = []

    start = time.perf_counter()

    with open(CSV_PATH, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            alerts = detector.process_frame(row)
            if alerts:
                generated_alerts.extend(alerts)

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    latency_us = (elapsed_ms / max(1, total_frames)) * 1000.0

    print(f"Processed & Evaluated Frames: {total_frames}")
    print(f"Total Execution Time:         {elapsed_ms:.2f} ms")
    print(f"Average Frame Latency:        {latency_us:.2f} microseconds")
    print(f"Alerts Triggered:             {len(generated_alerts)}")

    if len(generated_alerts) == 0:
        print("\n>>> [SUCCESS] ZERO FALSE POSITIVES CONFIRMED (FPR = 0.00%) <<<")
        print("Engine evaluated all frames and remained strictly within nominal envelope.")
    else:
        print("\n>>> [WARNING] FALSE POSITIVES TRIGGERED: <<<")
        for a in generated_alerts:
            print(f" - [{a.state}] {a.rule_id} at {a.flight_time_s}s: {a.description}")
        sys.exit(1)

    print("=" * 70)


if __name__ == "__main__":
    main()
