"""
ARES Disruptor - Step Jump Sensitivity Sweep & R5 Baseline Analysis
Evaluates detection boundary across small and medium GPS step jumps (5m to 100m).
Calculates unstale R5 baseline divergence.
"""

import csv
import math
import sys
from pathlib import Path
from detection import AnomalyDetector, haversine_distance_m, SchemaAdapter
from inject_sc01 import find_airborne_window, get_field

BASE_DIR = Path(__file__).resolve().parent.parent
NORMAL_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"

SWEEP_DISTANCES_M = [5.0, 10.0, 15.0, 20.0, 30.0, 50.0, 100.0]


def analyze_unstale_baseline():
    """Computes R5 divergence only on frames where raw GPS actually updated."""
    with open(NORMAL_CSV, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    divergences_all = []
    divergences_updated_only = []
    prev_raw = None

    for r in rows:
        raw_lat = SchemaAdapter.extract_float(r, "raw_lat")
        raw_lon = SchemaAdapter.extract_float(r, "raw_lon")
        fused_lat = SchemaAdapter.extract_float(r, "fused_lat")
        fused_lon = SchemaAdapter.extract_float(r, "fused_lon")
        alt_rel = SchemaAdapter.extract_float(r, "alt_rel", default=0.0)
        is_armed = SchemaAdapter.extract_bool_int(r, "is_armed", default=0)

        # Airborne frames only
        if is_armed and alt_rel >= 5.0:
            div = haversine_distance_m(raw_lat, raw_lon, fused_lat, fused_lon)
            divergences_all.append(div)

            if prev_raw is not None and (raw_lat != prev_raw[0] or raw_lon != prev_raw[1]):
                divergences_updated_only.append(div)

            prev_raw = (raw_lat, raw_lon)

    print("=" * 75)
    print("R5 BASELINE DIVERGENCE ANALYSIS (RAW GPS vs FUSED EKF)")
    print("=" * 75)
    print(f"All Airborne Frames (ZOH Lag Included):")
    print(f"  Mean: {sum(divergences_all)/len(divergences_all):.2f}m | Max: {max(divergences_all):.2f}m")
    if divergences_updated_only:
        mean_unstale = sum(divergences_updated_only)/len(divergences_updated_only)
        max_unstale = max(divergences_updated_only)
        print(f"Fresh Updates Only (Stale ZOH Lag Filtered):")
        print(f"  Mean: {mean_unstale:.2f}m | Max: {max_unstale:.2f}m | Margin at 25m Threshold: {25.0 - max_unstale:.2f}m")
    print("=" * 75 + "\n")


def run_sweep():
    with open(NORMAL_CSV, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames)
        rows = list(reader)

    attack_start_s, attack_end_s = find_airborne_window(rows)

    print("=" * 75)
    print("STEP JUMP SENSITIVITY SWEEP (Raw GPS Only, Airborne 140.09s - 155.09s)")
    print("=" * 75)
    print(f"{'Offset (m)':<12} | {'Detected':<10} | {'TTD (s)':<10} | {'Rules Fired':<30} | {'Min Threshold Gap'}")
    print("-" * 75)

    results = []

    for dist_m in SWEEP_DISTANCES_M:
        # Convert distance to latitude offset: 1 deg lat ~= 111,139 meters
        lat_offset = dist_m / 111139.0

        detector = AnomalyDetector()
        detected = False
        first_ttd = None
        rules_fired = set()

        for r in rows:
            row_copy = dict(r)
            t = float(get_field(row_copy, ["relative_time_sec", "timestamp_s", "time_sec"]))

            if attack_start_s <= t <= attack_end_s:
                # Displace raw GPS latitude only
                for lat_col in ["raw_lat", "gps_lat"]:
                    if lat_col in row_copy and row_copy[lat_col] != "":
                        row_copy[lat_col] = f"{float(row_copy[lat_col]) + lat_offset:.7f}"

            alerts = detector.process_frame(row_copy)
            for a in alerts:
                if a.state == "TRIGGERED":
                    rules_fired.add(a.rule_id)
                    if attack_start_s <= a.flight_time_s <= attack_end_s and first_ttd is None:
                        detected = True
                        first_ttd = max(0.0, a.flight_time_s - attack_start_s)

        rules_str = ", ".join(sorted(rules_fired)) if rules_fired else "None"
        ttd_str = f"{first_ttd:.2f}s" if detected and first_ttd is not None else "N/A"
        det_str = "YES" if detected else "NO"

        # Gap calculation relative to R5 warning (25m)
        gap = f"{25.0 - dist_m:+.1f}m to R5" if dist_m < 25.0 else f"{dist_m - 25.0:+.1f}m over R5"

        print(f"{dist_m:<12.1f} | {det_str:<10} | {ttd_str:<10} | {rules_str:<30} | {gap}")
        results.append((dist_m, det_str, ttd_str, rules_str))

    print("=" * 75)
    return results


if __name__ == "__main__":
    analyze_unstale_baseline()
    run_sweep()
