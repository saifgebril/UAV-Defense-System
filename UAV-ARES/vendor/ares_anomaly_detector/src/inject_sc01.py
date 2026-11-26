"""
ARES Disruptor - Attack Injector for SC-01 (GPS Kinematic Position Anomaly)
Dynamically selects an airborne cruise window (post-takeoff, altitude > 20m, speed > 15m/s).
Enforces strict physical flight guards and ground-truth labeling.
"""

import csv
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUTPUT_CSV = BASE_DIR / "data" / "processed" / "attack_flight_sc01.csv"

# Attack configuration: start 20s into verified airborne CIRCLE mode, last for 15s
ATTACK_DURATION_S = 15.0
POST_CIRCLE_START_OFFSET_S = 20.0

# Manipulation: ~134m horizontal displacement
LAT_OFFSET = 0.0010000
LON_OFFSET = 0.0008000


def get_field(row, aliases, default=None):
    for a in aliases:
        if a in row and row[a] != "":
            return row[a]
    if default is not None:
        return default
    raise KeyError(f"Missing mandatory field from aliases: {aliases}")


def find_airborne_window(rows):
    """Finds verified airborne CIRCLE flight window."""
    circle_start_time = None

    for row in rows:
        t = float(get_field(row, ["relative_time_sec", "timestamp_s", "time_sec"]))
        mode = str(get_field(row, ["flight_mode", "mode"])).strip().upper()
        alt = float(get_field(row, ["alt_relative", "pos_rel_alt_m"], 0.0))
        speed = float(get_field(row, ["groundspeed_fused", "vfr_groundspeed_mps"], 0.0))
        armed = str(get_field(row, ["is_armed", "armed"], "0")).strip().lower() in ("1", "true")

        if "CIRCLE" in mode and alt > 20.0 and speed > 15.0 and armed:
            if circle_start_time is None:
                circle_start_time = t
                break

    if circle_start_time is None:
        raise RuntimeError("No airborne CIRCLE mode with alt > 20m and speed > 15m/s found!")

    attack_start = circle_start_time + POST_CIRCLE_START_OFFSET_S
    attack_end = attack_start + ATTACK_DURATION_S
    return attack_start, attack_end


def inject_attack():
    if not INPUT_CSV.exists():
        print(f"[ERROR] Source file not found: {INPUT_CSV}")
        sys.exit(1)

    with open(INPUT_CSV, mode="r", encoding="utf-8") as fin:
        reader = csv.DictReader(fin)
        fieldnames = list(reader.fieldnames)
        rows = list(reader)

    if "is_attack" not in fieldnames:
        fieldnames.append("is_attack")

    attack_start_s, attack_end_s = find_airborne_window(rows)

    print("=" * 70)
    print("ARES Disruptor - SC-01 Dynamic Airborne Attack Generator")
    print(f"Source:              {INPUT_CSV.name}")
    print(f"Calculated Window:   {attack_start_s:.2f}s to {attack_end_s:.2f}s")
    print(f"Target:              {OUTPUT_CSV.name}")
    print("=" * 70)

    total_rows = 0
    attack_rows = 0
    rows_to_write = []

    for row in rows:
        total_rows += 1
        t = float(get_field(row, ["relative_time_sec", "timestamp_s", "time_sec"]))

        if attack_start_s <= t <= attack_end_s:
            # STRICT FLIGHT GUARDS ASSERTION
            alt = float(get_field(row, ["alt_relative", "pos_rel_alt_m"], 0.0))
            speed = float(get_field(row, ["groundspeed_fused", "vfr_groundspeed_mps"], 0.0))
            armed = str(get_field(row, ["is_armed", "armed"], "0")).strip().lower() in ("1", "true")

            assert armed, f"FAIL: Attack frame at t={t:.2f}s is not armed!"
            assert alt > 20.0, f"FAIL: Attack frame at t={t:.2f}s altitude {alt:.1f}m <= 20.0m!"
            assert speed > 15.0, f"FAIL: Attack frame at t={t:.2f}s speed {speed:.1f}m/s <= 15.0m/s!"

            attack_rows += 1
            row["is_attack"] = "1"

            # Manipulate raw GPS coordinates (simulating GPS spoofing)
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

    print(f"Total Frames Processed:   {total_rows}")
    print(f"Airborne Attack Frames:   {attack_rows} ({(attack_rows / total_rows) * 100:.1f}%)")
    assert attack_rows > 0, "FATAL: 0 attack frames injected!"
    print(f"[SUCCESS] Airborne attack dataset created: {OUTPUT_CSV.name}")
    print("=" * 70)


if __name__ == "__main__":
    inject_attack()
