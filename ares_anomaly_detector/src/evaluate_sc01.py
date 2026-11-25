"""
ARES Disruptor - Scenario Evaluation Harness
Evaluates event-level detection, strict TTD, and false alarms per flight-hour across SC-01, SC-01b, and SC-02.
Separates genuine pre-attack false alarms from end-of-attack de-injection artifacts, and exports per-scenario alert JSONs.
"""

import csv
import json
from pathlib import Path
from detection import AnomalyDetector, SchemaAdapter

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
    in_attack_rules = set()
    all_rules = {}

    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            t = SchemaAdapter.extract_float(row, "time")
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
                    all_rules[a.rule_id] = all_rules.get(a.rule_id, 0) + 1
                    if attack_start_time is not None and (attack_start_time <= t <= attack_end_time):
                        in_attack_rules.add(a.rule_id)
                        if a.state == "TRIGGERED" and first_detect_time is None:
                            first_detect_time = t

    duration_s = max(0.0, last_time - first_time) if (first_time is not None and last_time is not None) else 0.0
    flight_duration_h = max(1e-6, duration_s / 3600.0)

    detected = False
    ttd_s = None
    pre_attack_false_alerts = 0
    post_attack_deinjection_alerts = 0

    if attack_start_time is not None:
        for a in emitted_alerts:
            if a.state == "TRIGGERED":
                if attack_start_time <= a.flight_time_s <= attack_end_time:
                    detected = True
                elif a.flight_time_s < attack_start_time:
                    pre_attack_false_alerts += 1
                else:
                    post_attack_deinjection_alerts += 1

        if detected and first_detect_time is not None:
            ttd_s = max(0.0, first_detect_time - attack_start_time)

    pre_attack_far = pre_attack_false_alerts / flight_duration_h

    out_json_path = ALERT_OUTPUT_MAP.get(csv_path.name)
    if out_json_path is not None:
        out_json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_json_path, mode="w", encoding="utf-8") as jf:
            json.dump([a.to_dict() for a in emitted_alerts], jf, indent=2)

    print("-" * 80)
    print(f"Scenario:                      {scenario_name}")
    print(f"Flight Duration (Timestamps):  {duration_s:.2f}s ({flight_duration_h:.4f} hr)")
    print(f"Attack Window:                 {attack_start_time:.2f}s to {attack_end_time:.2f}s" if attack_start_time else "Attack Window: N/A")
    print(f"Detected:                      {'YES' if detected else 'NO'}")
    if detected and ttd_s is not None:
        print(f"Time-to-Detect (TTD):          {ttd_s:.2f} seconds")
    else:
        print("Time-to-Detect (TTD):          N/A (Not Detected during attack)")
    print(f"Total Emitted Events:          {len(emitted_alerts)}")
    if out_json_path is not None:
        print(f"Exported Alerts JSON:          {out_json_path.name} ({len(emitted_alerts)} events)")
    print(f"In-Attack Rules Fired:         {sorted(in_attack_rules) if in_attack_rules else 'None'}")
    print(f"All-Flight Event Breakdown:    {all_rules if all_rules else 'None'}")
    print(f"Pre-Attack False Alerts:       {pre_attack_false_alerts} (FAR = {pre_attack_far:.2f} alerts/flight-hour)")
    print(f"End-of-Attack / De-Injection:  {post_attack_deinjection_alerts} (trailing snap-back artifacts)")
    print("-" * 80)

    return {
        "scenario": scenario_name,
        "detected": "YES" if detected else "NO",
        "ttd": f"{ttd_s:.2f}s" if (detected and ttd_s is not None) else "N/A",
        "rules": sorted(in_attack_rules),
        "pre_false": pre_attack_false_alerts,
        "post_deinj": post_attack_deinjection_alerts,
        "far_per_hour": f"{pre_attack_far:.2f}",
    }


def main():
    print("=" * 80)
    print("ARES Disruptor - Multi-Scenario Anomaly Detection Evaluation")
    print("=" * 80)

    summary = []
    for name, path in SCENARIOS:
        res = evaluate_dataset(name, path)
        if res:
            summary.append(res)

    print("\n" + "=" * 80)
    print("FINAL BENCHMARK SUMMARY TABLE")
    print("=" * 80)
    print(f"{'Scenario':<22} | {'In-Attack Rules':<30} | {'Det':<4} | {'TTD':<7} | {'Pre-FA':<6} | {'Post-DeInj'}")
    print("-" * 80)
    for s in summary:
        rules_str = ",".join(s["rules"]) if s["rules"] else "None"
        print(f"{s['scenario']:<22} | {rules_str:<30} | {s['detected']:<4} | {s['ttd']:<7} | {s['pre_false']:<6} | {s['post_deinj']}")
    print("=" * 80)


if __name__ == "__main__":
    main()
