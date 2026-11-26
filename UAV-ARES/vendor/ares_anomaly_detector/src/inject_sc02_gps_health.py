"""
ARES Disruptor - Attack Injector for SC-02 (GPS Health Degradation & Jamming)
Simulates an RF jamming attack where fix_type drops to 1 (NO_FIX), satellites drop to 3,
and EPH spikes to 5.5m for 10 seconds during verified airborne CIRCLE flight.
"""

import csv
import sys
from pathlib import Path
from inject_sc01 import find_airborne_window, get_field

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUTPUT_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc02_health.csv"

JAMMING_DURATION_S = 10.0


def inject_sc02():
    if not INPUT_CSV.exists():
        print(f"[ERROR] Source file not found: {INPUT_CSV}")
        sys.exit(1)

    with open(INPUT_CSV, mode="r", encoding="utf-8") as fin:
        reader = csv.DictReader(fin)
        fieldnames = list(reader.fieldnames)
        rows = list(reader)

    if "is_attack" not in fieldnames:
        fieldnames.append("is_attack")

    attack_start_s, _ = find_airborne_window(rows)
    attack_end_s = attack_start_s + JAMMING_DURATION_S

    print("=" * 70)
    print("ARES Disruptor - SC-02 GPS Jamming / Degradation Generator")
    print(f"Jamming Window:      {attack_start_s:.2f}s to {attack_end_s:.2f}s (10.0s)")
    print(f"Target Output:       {OUTPUT_CSV.name}")
    print("=" * 70)

    attack_rows = 0
    rows_to_write = []

    for row in rows:
        t = float(get_field(row, ["relative_time_sec", "timestamp_s", "time_sec"]))

        if attack_start_s <= t <= attack_end_s:
            attack_rows += 1
            row["is_attack"] = "1"

            # Jamming signatures
            for fix_col in ["fix_type", "gps_fix_type"]:
                if fix_col in row:
                    row[fix_col] = "1"  # Drops from 3D_FIX to NO_FIX

            for sat_col in ["satellites_visible", "satellites", "gps_satellites_visible"]:
                if sat_col in row:
                    row[sat_col] = "3"  # Drops to 3 satellites (insufficient for 3D fix)

            for eph_col in ["eph", "gps_eph", "hdop"]:
                if eph_col in row:
                    row[eph_col] = "5.50"  # Spikes error to 5.5m
        else:
            row["is_attack"] = "0"

        rows_to_write.append(row)

    with open(OUTPUT_CSV, mode="w", encoding="utf-8", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_to_write)

    print(f"Injected Jamming Frames: {attack_rows}")
    print(f"[SUCCESS] Created {OUTPUT_CSV.name}")
    print("=" * 70)


if __name__ == "__main__":
    inject_sc02()
