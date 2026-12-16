#!/usr/bin/env python3
"""
ARES Disruptor - Telemetry Reader & Normalization Pipeline
Parses ArduPilot MAVLink .tlog files into synchronized tabular CSV datasets.
Uses Python standard libraries for maximum reliability and zero binary conflicts.
"""

import argparse
import csv
import math
from pathlib import Path
from pymavlink import mavutil

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TLOG = BASE_DIR / "data" / "raw" / "normal_flight_01.tlog"
DEFAULT_CSV = BASE_DIR / "data" / "processed" / "normal_flight_01.csv"

FIELDNAMES = [
    "timestamp", "relative_time_sec", "flight_mode", "is_armed",
    "lat", "lon", "alt_msl", "alt_relative",
    "vx", "vy", "vz", "heading", "groundspeed_fused",
    "raw_lat", "raw_lon", "raw_alt", "raw_vel", "raw_cog",
    "gps_fix_type", "satellites_visible", "eph", "epv",
    "roll_deg", "pitch_deg", "yaw_deg",
    "roll_rate_dps", "pitch_rate_dps", "yaw_rate_dps",
    "airspeed", "groundspeed_hud", "climb_rate", "throttle_pct",
    "battery_voltage_v", "battery_current_a",
    "raw_gps_time_s",   # GPS_RAW_INT.time_usec / 1e6: the receiver's own sample time (R1 timing)
]


class TelemetryReader:
    def __init__(self, tlog_path: str):
        self.tlog_path = str(tlog_path)
        if not Path(self.tlog_path).exists():
            raise FileNotFoundError(f"Telemetry log not found: {self.tlog_path}")

    def extract_to_csv(self, output_csv_path: str, filter_unlocked_gps: bool = True) -> int:
        mlog = mavutil.mavlink_connection(self.tlog_path)

        current_state = {k: 0.0 for k in FIELDNAMES}
        current_state["flight_mode"] = "UNKNOWN"
        current_state["is_armed"] = False
        current_state["gps_fix_type"] = 0
        current_state["satellites_visible"] = 0
        current_state["throttle_pct"] = 0
        current_state["eph"] = 99.99
        current_state["epv"] = 99.99

        first_timestamp = None
        record_count = 0
        modes_seen = set()

        out_path = Path(output_csv_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, mode="w", encoding="utf-8", newline="") as f_out:
            writer = csv.DictWriter(f_out, fieldnames=FIELDNAMES)
            writer.writeheader()

            while True:
                msg = mlog.recv_match(blocking=False)
                if msg is None:
                    break

                mtype = msg.get_type()
                t = getattr(msg, "_timestamp", 0.0)
                if first_timestamp is None and t > 0:
                    first_timestamp = t

                if mtype == "HEARTBEAT":
                    if getattr(msg, 'type', None) == mavutil.mavlink.MAV_TYPE_GCS:
                        continue
                    mode_str = mavutil.mode_string_v10(msg)
                    if mode_str:
                        current_state["flight_mode"] = mode_str
                        modes_seen.add(mode_str)
                    current_state["is_armed"] = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)

                elif mtype == "ATTITUDE":
                    current_state["roll_deg"] = round(math.degrees(msg.roll), 2)
                    current_state["pitch_deg"] = round(math.degrees(msg.pitch), 2)
                    current_state["yaw_deg"] = round((math.degrees(msg.yaw) + 360.0) % 360.0, 2)
                    current_state["roll_rate_dps"] = round(math.degrees(msg.rollspeed), 2)
                    current_state["pitch_rate_dps"] = round(math.degrees(msg.pitchspeed), 2)
                    current_state["yaw_rate_dps"] = round(math.degrees(msg.yawspeed), 2)

                elif mtype == "GPS_RAW_INT":
                    current_state["raw_lat"] = round(msg.lat / 1e7, 7)
                    current_state["raw_lon"] = round(msg.lon / 1e7, 7)
                    current_state["raw_alt"] = round(msg.alt / 1000.0, 2)
                    current_state["raw_vel"] = round(msg.vel / 100.0, 2)
                    current_state["raw_cog"] = round(msg.cog / 100.0, 2)
                    current_state["gps_fix_type"] = msg.fix_type
                    current_state["satellites_visible"] = msg.satellites_visible
                    current_state["eph"] = round(msg.eph / 100.0, 2) if hasattr(msg, "eph") else 0.0
                    current_state["epv"] = round(msg.epv / 100.0, 2) if hasattr(msg, "epv") else 0.0
                    current_state["raw_gps_time_s"] = round(msg.time_usec / 1e6, 6) if getattr(msg, "time_usec", 0) else ""

                elif mtype == "VFR_HUD":
                    current_state["airspeed"] = round(msg.airspeed, 2)
                    current_state["groundspeed_hud"] = round(msg.groundspeed, 2)
                    current_state["climb_rate"] = round(msg.climb, 2)
                    current_state["throttle_pct"] = msg.throttle

                elif mtype == "SYS_STATUS":
                    current_state["battery_voltage_v"] = round(msg.voltage_battery / 1000.0, 2)
                    current_state["battery_current_a"] = round(msg.current_battery / 100.0, 2) if msg.current_battery != -1 else 0.0

                elif mtype == "GLOBAL_POSITION_INT":
                    current_state["timestamp"] = round(t, 4)
                    current_state["relative_time_sec"] = round(t - first_timestamp, 2) if first_timestamp else 0.0
                    current_state["lat"] = round(msg.lat / 1e7, 7)
                    current_state["lon"] = round(msg.lon / 1e7, 7)
                    current_state["alt_msl"] = round(msg.alt / 1000.0, 2)
                    current_state["alt_relative"] = round(msg.relative_alt / 1000.0, 2)
                    current_state["vx"] = round(msg.vx / 100.0, 2)
                    current_state["vy"] = round(msg.vy / 100.0, 2)
                    current_state["vz"] = round(msg.vz / 100.0, 2)
                    current_state["heading"] = round(msg.hdg / 100.0, 2)
                    current_state["groundspeed_fused"] = round(math.hypot(current_state["vx"], current_state["vy"]), 2)

                    if filter_unlocked_gps:
                        if current_state["gps_fix_type"] < 3 or (current_state["lat"] == 0.0 and current_state["lon"] == 0.0):
                            continue

                    writer.writerow(current_state)
                    record_count += 1

        print("=" * 65)
        print("[SUCCESS] Parsed and exported telemetry successfully!")
        print(f"[*] Output CSV        : {output_csv_path}")
        print(f"[*] Synchronized Rows : {record_count:,}")
        print(f"[*] Flight Modes Seen : {sorted(list(modes_seen))}")
        print("=" * 65)
        return record_count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ARES MAVLink Telemetry Extractor")
    parser.add_argument("--input", "-i", type=str, default=str(DEFAULT_TLOG), help="Path to raw .tlog file")
    parser.add_argument("--output", "-o", type=str, default=str(DEFAULT_CSV), help="Path for exported CSV")
    args = parser.parse_args()

    reader = TelemetryReader(args.input)
    reader.extract_to_csv(args.output, filter_unlocked_gps=True)
