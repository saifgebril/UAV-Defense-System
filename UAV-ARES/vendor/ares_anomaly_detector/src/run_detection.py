"""
ARES Disruptor - Anomaly Detection Baseline Validation
Streams nominal SITL telemetry to verify zero false alarms and measure baseline FAR.
"""

import csv
import sys
import time
from pathlib import Path
from detection import AnomalyDetector, SchemaAdapter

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
    first_time = None
    last_time = None
    generated_alerts = []

    start = time.perf_counter()

    with open(CSV_PATH, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            t = SchemaAdapter.extract_float(row, "time")
            if first_time is None:
                first_time = t
            last_time = t

            alerts = detector.process_frame(row)
            if alerts:
                generated_alerts.extend(alerts)

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    latency_us = (elapsed_ms / max(1, total_frames)) * 1000.0

    duration_s = max(0.0, last_time - first_time) if (first_time is not None and last_time is not None) else 0.0
    duration_h = max(1e-6, duration_s / 3600.0)
    triggered_alerts = [a for a in generated_alerts if a.state == "TRIGGERED"]
    far_per_hour = len(triggered_alerts) / duration_h

    print(f"Processed & Evaluated Frames: {total_frames}")
    print(f"Flight Duration (Timestamps): {duration_s:.2f} s ({duration_h:.4f} hr)")
    print(f"Total Execution Time:         {elapsed_ms:.2f} ms")
    print(f"Average Frame Latency:        {latency_us:.2f} microseconds")
    print(f"False Alerts (TRIGGERED):     {len(triggered_alerts)} (total events: {len(generated_alerts)})")
    print(f"Baseline False Alarm Rate:    {far_per_hour:.2f} alerts/flight-hour")

    if len(triggered_alerts) == 0 and len(generated_alerts) == 0:
        print("\n>>> [SUCCESS] ZERO FALSE ALARMS CONFIRMED (FAR = 0.00 alerts/flight-hour) <<<")
        print("Engine evaluated all frames and remained strictly within nominal envelope.")
    else:
        print("\n>>> [WARNING] FALSE ALERTS TRIGGERED: <<<")
        for a in generated_alerts:
            print(f" - [{a.state}] {a.rule_id} at {a.flight_time_s}s: {a.description}")
        sys.exit(1)

    print("=" * 70)


if __name__ == "__main__":
    main()
