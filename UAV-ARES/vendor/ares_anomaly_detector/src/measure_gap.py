"""Calibration probe: cumulative GPS-vs-deadreckoning position gap (R6 held-offset).
Reproduces the detector's accumulation independently so hold_* thresholds can be
set from normal-flight statistics. Not a detector dependency."""
import csv, math
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def ne(lat1, lon1, lat2, lon2):
    R = 6371000.0
    dn = math.radians(lat2 - lat1) * R
    de = math.radians(lon2 - lon1) * R * math.cos(math.radians((lat1 + lat2) / 2.0))
    return dn, de


def run(csvp, label):
    if not Path(csvp).exists():
        print(f"{label}: MISSING {csvp}")
        return
    rows = list(csv.DictReader(open(csvp, encoding="utf-8")))
    gn = ge = 0.0
    prev = None
    start = None
    vals = []
    for r in rows:
        t = float(r["relative_time_sec"])
        armed = str(r.get("is_armed", "")).strip().lower() in ("1", "true", "yes")
        alt = float(r.get("alt_relative", 0) or 0)
        if start is None:
            start = t
        airborne = armed and alt >= 5.0 and (t - start) >= 10.0
        if not airborne:
            gn = ge = 0.0
            prev = None
            continue
        rlat = float(r["raw_lat"]); rlon = float(r["raw_lon"])
        vx = float(r.get("vx", 0) or 0); vy = float(r.get("vy", 0) or 0)
        if prev is not None:
            dt = t - prev[2]
            if dt > 0.05:
                dn, de = ne(prev[0], prev[1], rlat, rlon)
                gn += dn - vx * dt
                ge += de - vy * dt
        prev = (rlat, rlon, t)
        vals.append(math.hypot(gn, ge))
    if not vals:
        print(f"{label}: no airborne frames")
        return
    vals_sorted = sorted(vals)
    p99 = vals_sorted[max(0, int(0.99 * len(vals_sorted)) - 1)]
    print(f"{label:<10} airborne_frames={len(vals):<5} max_gap={max(vals):7.1f}m  p99={p99:6.1f}m  final={vals[-1]:7.1f}m")


if __name__ == "__main__":
    run(BASE / "data/processed/normal_flight_01.csv", "NORMAL")
    run(BASE / "data/processed/attack_flight_sc01b_drift.csv", "SC-01b")
    run(BASE / "data/processed/attack_flight_sc01.csv", "SC-01")
    run(BASE / "data/processed/attack_flight_sc02_health.csv", "SC-02")
