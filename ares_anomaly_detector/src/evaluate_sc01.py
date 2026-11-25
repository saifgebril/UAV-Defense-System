"""
ARES Disruptor - Scenario Evaluation Harness
Evaluates event-level detection, strict TTD, and false alarms per flight-hour across SC-01, SC-01b, and SC-02.
Alerts triggered after attack termination are rejected, and per-scenario alert JSONs are exported for downstream consumers.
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
    ("SC-02 (GPS Jamming)", BASE_DIR / "data" / "processed" / "attack_flight_sc02_health.csv"),
]

ALERT_OUTPUT_MAP = {
    "attack_flight_sc01.csv": BASE_DIR / "data" / "processed" / "alerts_sc01.json",
    "attack_flight_sc01b_drift.csv": BASE_DIR / "data" / "processed" / "alerts_sc01b.json",
    "attack_flight_sc02_health.csv": BASE_DIR / "data" / "processed" / "alerts_sc02.json",
}


def evaluate_dataset(scenario_name: str, csv_path: Path):
    if not csv_path.exists():
        print(f"[SKIP] {scenario_name}: File not found ({csv_path.name})")
        return None

    detector = AnomalyDetector()

    total_frames = 0
    attack_start_time = None
    attack_end_time = None
    first_time = None
    last_time = None

    emitted_alerts = []
    first_detect_time = None
    rule_detections = {}

    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            t = float(row.get("relative_time_sec") or row.get("timestamp_s", 0.0))
            if first_time is None:
                first_time = t
            last_time = t

            is_attack = int(row.get("is_attack", 0))
            if is_attack == 1:
                if attack_start_time is None:
                    attack_start_time = t
                attack_end_time = t

            alerts = detector.process_frame(row)
            if alerts:
                for a in alerts:
                    emitted_alerts.append(a)
                    rule_detections[a.rule_id] = rule_detections.get(a.rule_id, 0) + 1
                    if a.state == "TRIGGERED" and first_detect_time is None:
                        if attack_start_time is not None and (attack_start_time <= t <= attack_end_time):
                            first_detect_time = t

    flight_duration_h = max(0.0001, (last_time - first_time) / 3600.0) if (first_time and last_time) else 0.0001

    detected = False
    ttd_s = None
    false_alerts_outside = 0

    if attack_start_time is not None:
        for a in emitted_alerts:
            if a.state == "TRIGGERED":
                if attack_start_time <= a.flight_time_s <= attack_end_time:
                    detected = True
                else:
                    false_alerts_outside += 1

        if detected and first_detect_time is not None:
            ttd_s = max(0.0, first_detect_time - attack_start_time)

    far_per_hour = false_alerts_outside / flight_duration_h

    out_json_path = ALERT_OUTPUT_MAP.get(csv_path.name)
    if out_json_path is not None:
        out_json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_json_path, mode="w", encoding="utf-8") as jf:
            json.dump([a.to_dict() for a in emitted_alerts], jf, indent=2)

    print("-" * 75)
    print(f"Scenario:                   {scenario_name}")
    print(f"Attack Window:              {attack_start_time:.2f}s to {attack_end_time:.2f}s" if attack_start_time else "Attack Window: N/A")
    print(f"Detected:                   {'YES' if detected else 'NO'}")
    if detected and ttd_s is not None:
        print(f"Time-to-Detect (TTD):       {ttd_s:.2f} seconds")
    else:
        print("Time-to-Detect (TTD):       N/A (Not Detected during attack)")
    print(f"Total Emitted Alerts:       {len(emitted_alerts)}")
    if out_json_path is not None:
        print(f"Exported Alerts JSON:       {out_json_path.name} ({len(emitted_alerts)} events)")
    print(f"Rule Trigger Breakdown:     {rule_detections if rule_detections else 'None'}")
    print(f"False Alerts Outside:       {false_alerts_outside}")
    print(f"False Alarm Rate (FAR):     {far_per_hour:.2f} alerts/flight-hour")
    print("-" * 75)

    return {
        "scenario": scenario_name,
        "detected": "YES" if detected else "NO",
        "ttd": f"{ttd_s:.2f}s" if (detected and ttd_s is not None) else "N/A",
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
    print(f"{'Scenario':<25} | {'Rules Fired':<25} | {'Detected':<8} | {'TTD (s)':<8} | {'False Alerts'}")
    print("-" * 75)
    for s in summary:
        rules_str = ",".join(s['rules']) if s['rules'] else "None"
        print(f"{s['scenario']:<25} | {rules_str:<25} | {s['detected']:<8} | {s['ttd']:<8} | {s['false_alerts']}")
    print("=" * 75)


if __name__ == "__main__":
    main()
