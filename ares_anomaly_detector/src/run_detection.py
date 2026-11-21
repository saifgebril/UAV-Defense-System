"""
ARES Disruptor - Anomaly Detection Baseline Validation
"""

import csv
import sys
import time
from pathlib import Path
from detection import AnomalyDetector

CSV_PATH = Path("/home/yassin/ares_anomaly_detector/data/processed/normal_flight_01.csv")

def main():
    if not CSV_PATH.exists():
        print(f"[ERROR] File not found: {CSV_PATH}")
        sys.exit(1)

    print("=" * 65)
    print("ARES Disruptor - Anomaly Detection Baseline Validation")
    print(f"Target Telemetry: {CSV_PATH.name}")
    print("=" * 65)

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

    print(f"\nProcessed Frames:           {total_frames}")
    print(f"Execution Time:             {elapsed_ms:.2f} ms")
    print(f"Average Frame Latency:      {latency_us:.2f} microseconds")
    print(f"Alerts Triggered:           {len(generated_alerts)}")

    if len(generated_alerts) == 0:
        print("\n>>> [SUCCESS] ZERO FALSE POSITIVES CONFIRMED (FPR = 0.00%) <<<")
        print("Engine is mathematically clean and ready for attack injection.")
    else:
        print("\n>>> [WARNING] FALSE POSITIVES TRIGGERED: <<<")
        for a in generated_alerts:
            print(f" - [{a.state}] {a.rule_id} at {a.flight_time_s}s: {a.description}")

    print("=" * 65)

if __name__ == "__main__":
    main()
