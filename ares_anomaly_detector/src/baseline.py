#!/usr/bin/env python3
"""
ARES Disruptor - Normal Flight Baseline Profiler
Extracts empirical sensor bounds and statistical thresholds from nominal flight data.
Outputs a clean baseline_profile.json for the detection engine.
"""

import csv
import json
import math
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"
OUT_JSON = BASE_DIR / "data" / "processed" / "baseline_profile.json"


def haversine_distance_m(lat1, lon1, lat2, lon2):
    """Calculates great-circle distance between two GPS coordinates in meters."""
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c


def compute_stats(values):
    """Computes basic descriptive statistics for a list of floats."""
    if not values:
        return {"min": 0.0, "max": 0.0, "mean": 0.0, "std": 0.0, "p99": 0.0}
    n = len(values)
    mean_val = sum(values) / n
    variance = sum((x - mean_val) ** 2 for x in values) / n
    std_val = math.sqrt(variance)
    sorted_vals = sorted(values)
    p99_idx = min(int(0.99 * n), n - 1)

    return {
        "min": round(sorted_vals[0], 3),
        "max": round(sorted_vals[-1], 3),
        "mean": round(mean_val, 3),
        "std": round(std_val, 3),
        "p99": round(sorted_vals[p99_idx], 3),
    }


def build_baseline(csv_path: Path, out_json_path: Path):
    if not csv_path.exists():
        print(f"[!] Error: {csv_path} not found.")
        sys.exit(1)

    gps_discrepancy = []
    speed_delta = []
    airspeed = []
    groundspeed = []
    roll_angles = []
    pitch_angles = []
    climb_rates = []

    total_rows = 0
    armed_flying_rows = 0

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_rows += 1
            alt = float(row["alt_relative"])

            if alt > 5.0:
                armed_flying_rows += 1

                dist = haversine_distance_m(
                    float(row["lat"]),
                    float(row["lon"]),
                    float(row["raw_lat"]),
                    float(row["raw_lon"]),
                )
                gps_discrepancy.append(dist)

                aspd = float(row["airspeed"])
                gspd = float(row["groundspeed_fused"])
                airspeed.append(aspd)
                groundspeed.append(gspd)
                speed_delta.append(abs(aspd - gspd))

                roll_angles.append(abs(float(row["roll_deg"])))
                pitch_angles.append(float(row["pitch_deg"]))
                climb_rates.append(float(row["climb_rate"]))

    div_stats = compute_stats(gps_discrepancy)
    spd_stats = compute_stats(speed_delta)
    roll_stats = compute_stats(roll_angles)

    baseline = {
        "metadata": {
            "source_csv": csv_path.name,
            "total_samples": total_rows,
            "airborne_samples": armed_flying_rows,
        },
        "sensor_bounds": {
            "gps_divergence_m": div_stats,
            "speed_discrepancy_mps": spd_stats,
            "airspeed_mps": compute_stats(airspeed),
            "groundspeed_mps": compute_stats(groundspeed),
            "roll_abs_deg": roll_stats,
            "pitch_deg": compute_stats(pitch_angles),
            "climb_rate_mps": compute_stats(climb_rates),
        },
        "recommended_thresholds": {
            "gps_divergence_warning_m": round(max(div_stats["p99"] * 3.0, 5.0), 2),
            "gps_divergence_critical_m": round(max(div_stats["p99"] * 6.0, 15.0), 2),
            "speed_delta_critical_mps": round(max(spd_stats["p99"] * 2.5, 8.0), 2),
            # Derived from empirical ArduPlane p99 roll (53.7 deg * 1.2 ~= 64.4 deg)
            "max_allowable_roll_deg": round(max(roll_stats["p99"] * 1.2, 60.0), 1),
            "max_allowable_pitch_deg": 25.0,
            "min_satellite_count": 6,
        },
    }

    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_json_path, "w", encoding="utf-8") as out_f:
        json.dump(baseline, out_f, indent=4)

    print("=" * 65)
    print(f"[SUCCESS] Baseline profile calculated and saved to: {out_json_path}")
    print("=" * 65)
    print(f"Airborne Samples Analyzed : {armed_flying_rows:,}")
    print("\nEmpirical Sensor Statistics (Normal Airborne Flight):")
    for key, stats in baseline["sensor_bounds"].items():
        print(f"  - {key:<24}: Mean={stats['mean']:<6} | Std={stats['std']:<6} | 99th%={stats['p99']:<6} | Max={stats['max']}")
    print("\nCalibrated Detection Thresholds:")
    for rule, val in baseline["recommended_thresholds"].items():
        print(f"  * {rule:<30}: {val}")
    print("=" * 65)


if __name__ == "__main__":
    build_baseline(CSV_PATH, OUT_JSON)
