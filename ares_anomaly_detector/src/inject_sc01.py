"""
ARES Disruptor - Attack Injector for SC-01 (GPS Kinematic Manipulation)
Reference: SC-01: Navigation Position Anomaly Specification Draft

Reads nominal telemetry and injects an unrealistic GPS displacement during cruise.
Uses portable path resolution and canonical column mapping.
"""

import csv
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUTPUT_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc01.csv"

ATTACK_START_S = 50.0
ATTACK_END_S = 65.0

# 0.001 deg lat ~= 111m, 0.0008 deg lon ~= 75m -> Total jump ~134m
LAT_OFFSET = 0.0010000
LON_OFFSET = 0.0008000


def get_time(row):
    for col in ["relative_time_sec", "timestamp_s", "time_sec"]:
        if col in row and row[col] != "":
            return float(row[col])
    raise KeyError(f"No time column found in row. Available keys: {list(row.keys())}")


def inject_attack():
    if not INPUT_CSV.exists():
        print(f"[ERROR] Source file not found: {INPUT_CSV}")
        sys.exit(1)

    print("=" * 65)
    print("ARES Disruptor - SC-01 Synthetic Attack Generator")
    print(f"Source:        {INPUT_CSV.name}")
    print(f"Attack Window: {ATTACK_START_S}s to {ATTACK_END_S}s")
    print(f"Target:        {OUTPUT_CSV.name}")
    print("=" * 65)

    total_rows = 0
    attack_rows = 0
    rows_to_write = []

    with open(INPUT_CSV, mode="r", encoding="utf-8") as fin:
        reader = csv.DictReader(fin)
        fieldnames = list(reader.fieldnames)
        if "is_attack" not in fieldnames:
            fieldnames.append("is_attack")

        for row in reader:
            total_rows += 1
            t = get_time(row)

            if ATTACK_START_S <= t <= ATTACK_END_S:
                attack_rows += 1
                row["is_attack"] = "1"
                
                # Manipulate raw GPS coordinates (simulating GPS receiver spoofing)
                for lat_col in ["raw_lat", "gps_lat"]:
                    if lat_col in row and row[lat_col] != "":
                        row[lat_col] = f"{float(row[lat_col]) + LAT_OFFSET:.7f}"
                        
                for lon_col in ["raw_lon", "gps_lon"]:
                    if lon_col in row and row[lon_col] != "":
                        row[lon_col] = f"{float(row[lon_col]) + LON_OFFSET:.7f}"
            else:
                row["is_attack"] = "0"

            rows_to_write.append(row)

    with open(OUTPUT_CSV, mode="w", encoding="utf-8", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_to_write)

    print(f"\nTotal Frames Processed: {total_rows}")
    print(f"Attack Frames Injected: {attack_rows} ({(attack_rows / max(1, total_rows)) * 100:.1f}%)")
    assert attack_rows > 0, "[FATAL] 0 attack frames injected! Check time window."
    print(f"[SUCCESS] Dataset created: {OUTPUT_CSV}")
    print("=" * 65)


if __name__ == "__main__":
    inject_attack()
