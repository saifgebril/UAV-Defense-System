"""
ARES Disruptor - SC-01 Attack Evaluation Benchmark
Measures Precision, Recall, F1-Score, Detection Latency (TTD),
and exports the formal JSON alert contract for Saif Osama and Gazairy.
"""

import csv
import json
import sys
from pathlib import Path
from detection import AnomalyDetector

BASE_DIR = Path(__file__).resolve().parent.parent
ATTACK_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc01.csv"
ALERTS_JSON_OUT = BASE_DIR / "data" / "processed" / "alerts_sc01.json"


def evaluate_scenario():
    if not ATTACK_CSV.exists():
        print(f"[ERROR] Attack telemetry not found: {ATTACK_CSV}")
        sys.exit(1)

    print("=" * 70)
    print("ARES Disruptor - SC-01 Attack Detection & Impact Benchmark")
    print(f"Target Dataset: {ATTACK_CSV.name}")
    print("=" * 70)

    detector = AnomalyDetector()

    total_frames = 0
    ground_truth_attacks = 0
    true_positives = 0
    false_positives = 0
    false_negatives = 0
    true_negatives = 0

    first_attack_time = None
    first_detection_time = None
    collected_alerts = []

    with open(ATTACK_CSV, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_frames += 1
            t = float(row.get("relative_time_sec") or row.get("timestamp_s", 0.0))
            is_attack_label = int(row.get("is_attack", 0))

            if is_attack_label == 1:
                ground_truth_attacks += 1
                if first_attack_time is None:
                    first_attack_time = t

            alerts = detector.process_frame(row)

            is_alerting = any(a.state in ("TRIGGERED", "ACTIVE") for a in alerts) or \
                          any(s.is_active for s in detector.rule_states.values())

            if alerts:
                for a in alerts:
                    collected_alerts.append(a.to_dict())
                    if first_detection_time is None and a.state == "TRIGGERED":
                        first_detection_time = t

            if is_attack_label == 1 and is_alerting:
                true_positives += 1
            elif is_attack_label == 0 and is_alerting:
                false_positives += 1
            elif is_attack_label == 1 and not is_alerting:
                false_negatives += 1
            else:
                true_negatives += 1

    precision = (true_positives / (true_positives + false_positives)) if (true_positives + false_positives) > 0 else 0.0
    recall = (true_positives / (true_positives + false_negatives)) if (true_positives + false_negatives) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    ttd_s = (first_detection_time - first_attack_time) if (first_detection_time and first_attack_time) else None

    with open(ALERTS_JSON_OUT, mode="w", encoding="utf-8") as jf:
        json.dump(collected_alerts, jf, indent=2)

    print(f"Total Flight Frames:        {total_frames}")
    print(f"Ground Truth Attack Frames: {ground_truth_attacks}")
    print(f"True Positives:             {true_positives}")
    print(f"False Positives:            {false_positives}")
    print(f"False Negatives:            {false_negatives}")
    print("-" * 70)
    print(f"Precision:                  {precision * 100:.2f}%")
    print(f"Recall:                     {recall * 100:.2f}%")
    print(f"F1-Score:                   {f1 * 100:.2f}%")
    if ttd_s is not None:
        print(f"Time-to-Detect (TTD):       {ttd_s:.2f} seconds ({int(round(ttd_s * 10))} frames at 10 Hz)")
    print(f"Emitted Lifecycle Alerts:   {len(collected_alerts)} events")
    print(f"[EXPORT] Saved Contract:    {ALERTS_JSON_OUT.name}")
    print("=" * 70)


if __name__ == "__main__":
    evaluate_scenario()
