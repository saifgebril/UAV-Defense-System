"""
ARES Disruptor - Attack Injector for SC-01 (GPS Kinematic Manipulation)
Reference: SC-01: Navigation Position Anomaly Specification Draft

Takes nominal telemetry and injects an unrealistic GPS position jump during cruise.
Includes ground-truth labeling for quantitative benchmarking.
"""

import csv
import sys
from pathlib import Path

INPUT_CSV = Path("/home/yassin/ares_anomaly_detector/data/processed/normal_flight_01.csv")
OUTPUT_CSV = Path("/home/yassin/ares_anomaly_detector/data/processed/attack_flight_sc01.csv")

# Attack Window: Inject between flight_time 50.0s and 65.0s (airborne CIRCLE mode)
ATTACK_START_S = 50.0
ATTACK_END_S = 65.0

# Manipulation displacement: ~110m jump (0.001 deg lat approx 111m)
LAT_OFFSET = 0.0010000 
LON_OFFSET = 0.0008000

def inject_attack():
    if not INPUT_CSV.exists():
        print(f"[ERROR] Source file not found: {INPUT_CSV}")
        sys.exit(1)

    print("=" * 65)
    print("ARES Disruptor - SC-01 Synthetic Attack Generator")
    print(f"Source Telemetry:    {INPUT_CSV.name}")
    print(f"Attack Window:       {ATTACK_START_S}s to {ATTACK_END_S}s")
    print(f"Target Output:       {OUTPUT_CSV.name}")
    print("=" * 65)

    total_rows = 0
    attack_rows = 0

    with open(INPUT_CSV, mode="r", encoding="utf-8") as fin:
        reader = csv.DictReader(fin)
        fieldnames = list(reader.fieldnames) + ["is_attack"]

        rows_to_write = []
        for row in reader:
            total_rows += 1
            t = float(row.get("timestamp_s", 0.0))

            if ATTACK_START_S <= t <= ATTACK_END_S:
                # Attack is active
                attack_rows += 1
                row["is_attack"] = "1"
                # Manipulate reported GPS coordinates
                orig_lat = float(row.get("gps_lat", 0.0))
                orig_lon = float(row.get("gps_lon", 0.0))
                row["gps_lat"] = f"{orig_lat + LAT_OFFSET:.7f}"
                row["gps_lon"] = f"{orig_lon + LON_OFFSET:.7f}"
                # Fused EKF position diverges from manipulated raw GPS
                orig_div = float(row.get("gps_ekf_divergence_m", 0.0))
                row["gps_ekf_divergence_m"] = f"{orig_div + 120.0:.2f}"
            else:
                row["is_attack"] = "0"

            rows_to_write.append(row)

    with open(OUTPUT_CSV, mode="w", encoding="utf-8", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_to_write)

    print(f"\nTotal Frames:           {total_rows}")
    print(f"Injected Attack Frames: {attack_rows} ({(attack_rows/total_rows)*100:.1f}% of flight)")
    print(f"[SUCCESS] Generated:    {OUTPUT_CSV.name}")
    print("=" * 65)

if __name__ == "__main__":
    inject_attack()
