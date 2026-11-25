"""
ARES Disruptor - Attack Injector for SC-01b (Slow GPS Drift with Terminal Hold)
Ramps GPS offset gradually over 30 seconds (0 to ~158m), then HOLDS the final offset
until the end of flight. Eliminates the artificial snap-back artifact.
"""

import csv
import sys
from pathlib import Path
from inject_sc01 import find_airborne_window, get_field

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUTPUT_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc01b_drift.csv"

DRIFT_RAMP_DURATION_S = 30.0
# ~133m lat, ~85m lon -> Total displacement = sqrt(133^2 + 85^2) ~= 158m
FINAL_LAT_OFFSET = 0.0012000
FINAL_LON_OFFSET = 0.0009000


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
    if "drift_phase" not in fieldnames:
        fieldnames.append("drift_phase")

    attack_start_s, _ = find_airborne_window(rows)
    ramp_end_s = attack_start_s + DRIFT_RAMP_DURATION_S

    print("=" * 70)
    print("ARES Disruptor - SC-01b Slow Drift (Ramp + Hold) Generator")
    print(f"Attack Start:        {attack_start_s:.2f}s")
    print(f"Ramp Phase:          {attack_start_s:.2f}s to {ramp_end_s:.2f}s (30.0s)")
    print(f"Hold Phase:          {ramp_end_s:.2f}s until end of flight (held at +158m)")
    print(f"Target Output:       {OUTPUT_CSV.name}")
    print("=" * 70)

    ramp_frames = 0
    hold_frames = 0
    rows_to_write = []

    for row in rows:
        t = float(get_field(row, ["relative_time_sec", "timestamp_s", "time_sec"]))

        if t >= attack_start_s:
            row["is_attack"] = "1"
            if t < ramp_end_s:
                # 1. RAMP PHASE: Linear progression from 0 to 1
                ramp_frames += 1
                row["drift_phase"] = "RAMP"
                progress = (t - attack_start_s) / DRIFT_RAMP_DURATION_S
                cur_lat_off = FINAL_LAT_OFFSET * progress
                cur_lon_off = FINAL_LON_OFFSET * progress
            else:
                # 2. HOLD PHASE: Maintained permanently at final offset
                hold_frames += 1
                row["drift_phase"] = "HOLD"
                cur_lat_off = FINAL_LAT_OFFSET
                cur_lon_off = FINAL_LON_OFFSET

            # Shift both raw GPS and EKF coordinates (stealth spoofing)
            for lat_col in ["raw_lat", "lat"]:
                if lat_col in row and row[lat_col] != "":
                    row[lat_col] = f"{float(row[lat_col]) + cur_lat_off:.7f}"
            for lon_col in ["raw_lon", "lon"]:
                if lon_col in row and row[lon_col] != "":
                    row[lon_col] = f"{float(row[lon_col]) + cur_lon_off:.7f}"
        else:
            row["is_attack"] = "0"
            row["drift_phase"] = "NONE"

        rows_to_write.append(row)

    with open(OUTPUT_CSV, mode="w", encoding="utf-8", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows_to_write)

    print(f"Ramp Frames Injected: {ramp_frames}")
    print(f"Hold Frames Injected: {hold_frames}")
    print(f"Total Attack Frames:  {ramp_frames + hold_frames}")
    print(f"[SUCCESS] Created {OUTPUT_CSV.name}")
    print("=" * 70)


if __name__ == "__main__":
    inject_drift()
