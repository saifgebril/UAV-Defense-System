"""
ARES Disruptor - R6 Drift-Rate Sensitivity Sweep & Turn/Circling Replay
1. Replays normal_flight_01.csv across flight modes and tight-turn segments to
   measure nominal R6 chord-shortening delta and margin below threshold.
2. Sweeps R6 stealth drift rates (1.0 to 15.0 m/s) using ramp + terminal hold.
3. Replays stealth drift across distinct circling/turning entry windows.
"""

import csv
import math
from collections import defaultdict, deque
from pathlib import Path
from detection import AnomalyDetector, haversine_distance_m, SchemaAdapter
from inject_sc01 import find_airborne_window, get_field

BASE_DIR = Path(__file__).resolve().parent.parent
NORMAL_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"

DRIFT_RATES_MPS = [1.0, 2.0, 3.0, 4.0, 4.5, 5.0, 5.27, 6.0, 8.0, 10.0, 15.0]
RAMP_DURATION_S = 30.0


def load_rows():
    with open(NORMAL_CSV, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def replay_turns_and_circling(rows):
    detector = AnomalyDetector()
    r6_cfg = detector.cfg["R6_DRIFT"]
    win_dur = float(r6_cfg["window_duration_s"])
    min_samples = int(r6_cfg["min_window_samples"])
    min_dt = float(r6_cfg["min_window_dt_s"])
    warn_mps = float(r6_cfg["warning_mps"])

    win = deque()
    start_t = None
    last_t = None
    min_gps_dt = float(detector.cfg["guards"]["min_gps_dt_s"])

    mode_stats = defaultdict(lambda: {
        "frames": 0,
        "deltas": [],
        "max_roll": 0.0,
        "max_yaw_rate": 0.0,
        "r6_alerts": 0,
        "all_alerts": 0,
    })
    turn_stats = {"frames": 0, "deltas": [], "r6_alerts": 0}

    for r in rows:
        t = SchemaAdapter.extract_float(r, "time")
        raw_lat = SchemaAdapter.extract_float(r, "raw_lat")
        raw_lon = SchemaAdapter.extract_float(r, "raw_lon")
        alt_rel = SchemaAdapter.extract_float(r, "alt_rel", default=0.0)
        gs = SchemaAdapter.extract_float(r, "groundspeed", default=0.0)
        mode = SchemaAdapter.extract_str(r, "flight_mode", default="UNKNOWN")
        armed = SchemaAdapter.extract_bool_int(r, "is_armed", default=0)
        roll_deg = abs(float(r.get("roll_deg") or 0.0))
        yaw_rate = abs(float(r.get("yaw_rate_dps") or 0.0))

        alerts = detector.process_frame(r)

        if start_t is None:
            start_t = t
        if last_t is None:
            last_t = t
            continue
        dt_frame = t - last_t
        last_t = t
        if dt_frame <= min_gps_dt:
            continue

        mode_stats[mode]["frames"] += 1
        mode_stats[mode]["max_roll"] = max(mode_stats[mode]["max_roll"], roll_deg)
        mode_stats[mode]["max_yaw_rate"] = max(mode_stats[mode]["max_yaw_rate"], yaw_rate)
        mode_stats[mode]["all_alerts"] += len(alerts)
        mode_stats[mode]["r6_alerts"] += sum(1 for a in alerts if a.rule_id == "R6_DRIFT")

        # Mirror detector's R6 window evaluation on airborne post-cold-start frames
        if armed and alt_rel >= 5.0 and (t - start_t) >= 10.0:
            win.append((t, raw_lat, raw_lon, gs))
            while win and (t - win[0][0]) > win_dur:
                win.popleft()

            if len(win) >= min_samples:
                t0, lat0, lon0, _ = win[0]
                dt_win = t - t0
                if dt_win >= min_dt:
                    dist_win = haversine_distance_m(lat0, lon0, raw_lat, raw_lon)
                    v_gps = dist_win / dt_win
                    avg_gs = sum(x[3] for x in win) / len(win)
                    delta = abs(v_gps - avg_gs)
                    mode_stats[mode]["deltas"].append(delta)

                    if roll_deg >= 20.0 or yaw_rate >= 10.0:
                        turn_stats["frames"] += 1
                        turn_stats["deltas"].append(delta)
                        turn_stats["r6_alerts"] += sum(1 for a in alerts if a.rule_id == "R6_DRIFT")

    print("=" * 85)
    print(f"R6 NOMINAL REPLAY OVER FLIGHT MODES, TURNS & CIRCLING (Threshold = {warn_mps:.1f} m/s)")
    print("=" * 85)
    print(f"{'Flight Mode':<18} | {'Frames':<6} | {'Max|Roll|':<9} | {'Max|YawR|':<9} | {'Mean R6':<8} | {'Max R6':<8} | {'Margin':<8} | {'R6 Alerts'}")
    print("-" * 85)
    for mode, st in mode_stats.items():
        if st["deltas"]:
            mean_d = sum(st["deltas"]) / len(st["deltas"])
            max_d = max(st["deltas"])
            margin = warn_mps - max_d
            mean_s, max_s, mar_s = f"{mean_d:.2f}", f"{max_d:.2f}", f"{margin:+.2f}"
        else:
            mean_s, max_s, mar_s = "N/A", "N/A", "N/A"
        print(f"{mode:<18} | {st['frames']:<6} | {st['max_roll']:<9.1f} | {st['max_yaw_rate']:<9.1f} | {mean_s:<8} | {max_s:<8} | {mar_s:<8} | {st['r6_alerts']}")

    print("-" * 85)
    if turn_stats["deltas"]:
        t_mean = sum(turn_stats["deltas"]) / len(turn_stats["deltas"])
        t_max = max(turn_stats["deltas"])
        print(f"Tight Turns (|Roll|>=20 deg or |YawRate|>=10 dps): frames={turn_stats['frames']}, "
              f"mean_R6={t_mean:.2f} m/s, max_R6={t_max:.2f} m/s, margin={warn_mps - t_max:+.2f} m/s, "
              f"R6_alerts={turn_stats['r6_alerts']}")
    print("=" * 85 + "\n")


def run_drift_eval(rows, attack_start_s, rate_mps, ramp_s=RAMP_DURATION_S):
    # Match SC-01b NE trajectory orientation (~4:3 N:E unit vector)
    vn = rate_mps * 0.8
    ve = rate_mps * 0.6
    ref_lat = float(rows[0]["lat"])
    meters_per_deg_lat = 111139.0
    meters_per_deg_lon = 111139.0 * math.cos(math.radians(ref_lat))

    detector = AnomalyDetector()
    detected = False
    first_ttd = None
    in_attack_rules = set()
    pre_attack_alerts = 0

    for r in rows:
        row_copy = dict(r)
        t = float(get_field(row_copy, ["relative_time_sec", "timestamp_s", "time_sec"]))

        if t >= attack_start_s:
            elapsed = min(t - attack_start_s, ramp_s)
            d_north_m = vn * elapsed
            d_east_m = ve * elapsed
            lat_off = d_north_m / meters_per_deg_lat
            lon_off = d_east_m / meters_per_deg_lon

            for col in ["raw_lat", "lat"]:
                if col in row_copy and row_copy[col] != "":
                    row_copy[col] = f"{float(row_copy[col]) + lat_off:.7f}"
            for col in ["raw_lon", "lon"]:
                if col in row_copy and row_copy[col] != "":
                    row_copy[col] = f"{float(row_copy[col]) + lon_off:.7f}"

        alerts = detector.process_frame(row_copy)
        for a in alerts:
            if a.state == "TRIGGERED":
                if a.flight_time_s < attack_start_s:
                    pre_attack_alerts += 1
                else:
                    in_attack_rules.add(a.rule_id)
                    if not detected:
                        detected = True
                        first_ttd = max(0.0, a.flight_time_s - attack_start_s)

    return detected, first_ttd, sorted(in_attack_rules), pre_attack_alerts


def sweep_drift_rates(rows):
    attack_start_s, _ = find_airborne_window(rows)

    print("=" * 85)
    print(f"R6 STEALTH DRIFT-RATE SENSITIVITY SWEEP (Start={attack_start_s:.2f}s, {RAMP_DURATION_S:.0f}s Ramp + Hold)")
    print("=" * 85)
    print(f"{'Drift (m/s)':<12} | {'Total Off(m)':<12} | {'Detected':<9} | {'TTD (s)':<9} | {'In-Attack Rules':<26} | {'Pre-Alerts'}")
    print("-" * 85)
    for rate in DRIFT_RATES_MPS:
        det, ttd, rules, pre = run_drift_eval(rows, attack_start_s, rate)
        rules_str = ", ".join(rules) if rules else "None"
        ttd_str = f"{ttd:.2f}s" if (det and ttd is not None) else "N/A"
        print(f"{rate:<12.2f} | {rate * RAMP_DURATION_S:<12.1f} | {'YES' if det else 'NO':<9} | {ttd_str:<9} | {rules_str:<26} | {pre}")
    print("=" * 85 + "\n")


def replay_drift_across_turn_windows(rows):
    # Test a moderate 5.5 m/s stealth drift injected at distinct circling/turning phases
    circle_times = [
        float(get_field(r, ["relative_time_sec", "timestamp_s", "time_sec"]))
        for r in rows
        if r.get("flight_mode") == "CIRCLE" and float(r.get("alt_relative") or 0.0) >= 20.0
    ]
    rtl_times = [
        float(get_field(r, ["relative_time_sec", "timestamp_s", "time_sec"]))
        for r in rows
        if r.get("flight_mode") == "RTL" and float(r.get("alt_relative") or 0.0) >= 20.0
    ]

    windows = []
    if circle_times:
        c0, c1 = circle_times[0], circle_times[-1]
        windows.append(("CIRCLE Start", c0))
        windows.append(("CIRCLE Quarter", c0 + 0.25 * (c1 - c0)))
        windows.append(("CIRCLE Mid", c0 + 0.50 * (c1 - c0)))
    if rtl_times:
        windows.append(("RTL Entry Turn", rtl_times[0]))

    print("=" * 85)
    print("R6 TURN-PHASE DRIFT REPLAY (5.50 m/s Stealth Drift Across Curved Segments)")
    print("=" * 85)
    print(f"{'Injection Phase':<20} | {'Start (s)':<10} | {'Detected':<9} | {'TTD (s)':<9} | {'Rules Fired'}")
    print("-" * 85)
    for label, t_start in windows:
        det, ttd, rules, _ = run_drift_eval(rows, t_start, rate_mps=5.5, ramp_s=20.0)
        rules_str = ", ".join(rules) if rules else "None"
        ttd_str = f"{ttd:.2f}s" if (det and ttd is not None) else "N/A"
        print(f"{label:<20} | {t_start:<10.2f} | {'YES' if det else 'NO':<9} | {ttd_str:<9} | {rules_str}")
    print("=" * 85)


if __name__ == "__main__":
    data_rows = load_rows()
    replay_turns_and_circling(data_rows)
    sweep_drift_rates(data_rows)
    replay_drift_across_turn_windows(data_rows)
