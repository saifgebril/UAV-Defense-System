"""
ARES Disruptor - Comprehensive Scenario Evaluation Harness
Evaluates event-level metrics, per-rule attribution, TTD, and false alarms per flight-hour.
Runs both SC-01 (Step Jump) and SC-01b (Slow Drift).
"""

import csv
import json
import sys
from pathlib import Path
from detection import AnomalyDetector

BASE_DIR = Path(__file__).resolve().parent.parent
SCENARIOS = [
    ("SC-01 (Step Jump)", BASE_DIR / "data" / "processed" / "attack_flight_sc01.csv"),
    ("SC-01b (Slow Drift)", BASE_DIR / "data" / "processed" / "attack_flight_sc01b_drift.csv"),
]

GRACE_PERIOD_S = 3.0  # Clearance hysteresis grace period


def evaluate_dataset(scenario_name: str, csv_path: Path):
    if not csv_path.exists():
        print(f"[SKIP] {scenario_name}: File not found ({csv_path.name})")
        return None

    detector = AnomalyDetector()

    total_frames = 0
    attack_frames = 0
    attack_start_time = None
    attack_end_time = None

    emitted_alerts = []
    first_detect_time = None
    rule_detections = {}

    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            t = float(row.get("relative_time_sec") or row.get("timestamp_s", 0.0))
            is_attack = int(row.get("is_attack", 0))

            if is_attack == 1:
                attack_frames += 1
                if attack_start_time is None:
                    attack_start_time = t
                attack_end_time = t

            alerts = detector.process_frame(row)
            if alerts:
                for a in alerts:
                    emitted_alerts.append(a)
                    rule_detections[a.rule_id] = rule_detections.get(a.rule_id, 0) + 1
                    if a.state in ("TRIGGERED", "ACTIVE") and first_detect_time is None:
                        if attack_start_time is not None and t >= (attack_start_time - 0.2):
                            first_detect_time = t

    flight_duration_h = (total_frames * 0.1) / 3600.0

    detected = False
    ttd_s = None
    false_alerts_outside = 0

    if attack_start_time is not None:
        for a in emitted_alerts:
            # Check if alert occurred within attack window (+ grace period)
            if (attack_start_time - 0.5) <= a.flight_time_s <= (attack_end_time + GRACE_PERIOD_S):
                if a.state == "TRIGGERED":
                    detected = True
            else:
                if a.state == "TRIGGERED":
                    false_alerts_outside += 1

        if detected and first_detect_time is not None:
            ttd_s = max(0.0, first_detect_time - attack_start_time)

    far_per_hour = false_alerts_outside / max(0.0001, flight_duration_h)

    print("-" * 75)
    print(f"Scenario:                   {scenario_name}")
    print(f"Attack Window:              {attack_start_time:.2f}s to {attack_end_time:.2f}s" if attack_start_time else "Attack Window: N/A")
    print(f"Detected:                   {'YES' if detected else 'NO'}")
    if ttd_s is not None:
        print(f"Time-to-Detect (TTD):       {ttd_s:.2f} seconds")
    else:
        print("Time-to-Detect (TTD):       N/A (Not Detected)")
    print(f"Total Emitted Alerts:       {len(emitted_alerts)}")
    print(f"Rule Trigger Breakdown:     {rule_detections}")
    print(f"False Alerts Outside:       {false_alerts_outside}")
    print(f"False Alarm Rate (FAR):     {far_per_hour:.2f} alerts/flight-hour")
    print("-" * 75)

    return {
        "scenario": scenario_name,
        "detected": "YES" if detected else "NO",
        "ttd": f"{ttd_s:.2f}s" if ttd_s is not None else "N/A",
        "rules": list(rule_detections.keys()),
        "false_alerts": false_alerts_outside,
        "far_per_hour": f"{far_per_hour:.2f}",
    }


def main():
    print("=" * 75)
    print("ARES Disruptor - Multi-Scenario Anomaly Detection Evaluation")
    print("=" * 75)

    summary = []
    for name, path in SCENARIOS:
        res = evaluate_dataset(name, path)
        if res:
            summary.append(res)

    print("\n" + "=" * 75)
    print("FINAL BENCHMARK SUMMARY TABLE")
    print("=" * 75)
    print(f"{'Scenario':<22} | {'Rules Fired':<20} | {'Detected':<8} | {'TTD (s)':<8} | {'False Alerts'}")
    print("-" * 75)
    for s in summary:
        rules_str = ",".join(s['rules']) if s['rules'] else "None"
        print(f"{s['scenario']:<22} | {rules_str:<20} | {s['detected']:<8} | {s['ttd']:<8} | {s['false_alerts']}")
    print("=" * 75)


if __name__ == "__main__":
    main()
