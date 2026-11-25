"""
ARES Disruptor - Attack Injector for SC-01b (Slow GPS Drift Manipulation)
Ramps GPS position gradually over 30 seconds (0 to ~150m).
Simulates advanced GPS spoofing where the EKF filter is deceived into following the drift.
"""

import csv
import sys
from pathlib import Path
from inject_sc01 import find_airborne_window, get_field

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUTPUT_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc01b_drift.csv"

DRIFT_DURATION_S = 30.0
FINAL_LAT_OFFSET = 0.0012000  # ~133 meters
FINAL_LON_OFFSET = 0.0009000  # ~85 meters


def inject_drift():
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
    attack_end_s = attack_start_s + DRIFT_DURATION_S

    print("=" * 70)
    print("ARES Disruptor - SC-01b Slow Drift Attack Generator")
    print(f"Drift Window:    {attack_start_s:.2f}s to {attack_end_s:.2f}s ({DRIFT_DURATION_S}s duration)")
    print(f"Target Output:   {OUTPUT_CSV.name}")
    print("=" * 70)

    attack_rows = 0
    rows_to_write = []

    for row in rows:
        t = float(get_field(row, ["relative_time_sec", "timestamp_s", "time_sec"]))

        if attack_start_s <= t <= attack_end_s:
            attack_rows += 1
            row["is_attack"] = "1"
            progress = (t - attack_start_s) / DRIFT_DURATION_S
            current_lat_off = FINAL_LAT_OFFSET * progress
            current_lon_off = FINAL_LON_OFFSET * progress

            # In slow drift, BOTH raw GPS and EKF follow the drift
            for lat_col in ["raw_lat", "lat"]:
                if lat_col in row and row[lat_col] != "":
                    row[lat_col] = f"{float(row[lat_col]) + current_lat_off:.7f}"
            for lon_col in ["raw_lon", "lon"]:
                if lon_col in row and row[lon_col] != "":
                    row[lon_col] = f"{float(row[lon_col]) + current_lon_off:.7f}"
        else:
            row["is_attack"] = "0"

        rows_to_write.append(row)

    with open(OUTPUT_CSV, mode="w", encoding="utf-8", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_to_write)

    print(f"Injected Drift Frames: {attack_rows}")
    print(f"[SUCCESS] Created {OUTPUT_CSV.name}")
    print("=" * 70)


if __name__ == "__main__":
    inject_drift()
