import sys
from pathlib import Path
from pymavlink import mavutil

BASE_DIR = Path(__file__).resolve().parent.parent
TLOG_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE_DIR / "data" / "raw" / "normal_flight_01.tlog"

print(f"[+] Inspecting flight log: {TLOG_PATH}\n")
if not TLOG_PATH.exists():
    print(f"[ERROR] Telemetry log not found: {TLOG_PATH}")
    sys.exit(1)

mlog = mavutil.mavlink_connection(str(TLOG_PATH))

counts = {
    "HEARTBEAT": 0,
    "GLOBAL_POSITION_INT": 0,
    "GPS_RAW_INT": 0,
    "ATTITUDE": 0,
    "VFR_HUD": 0,
    "SYS_STATUS": 0,
}

modes_seen = set()
sample_packet = {}

while True:
    msg = mlog.recv_match(blocking=False)
    if msg is None:
        break

    mtype = msg.get_type()
    if mtype in counts:
        counts[mtype] += 1
        if mtype not in sample_packet:
            sample_packet[mtype] = msg

    if mtype == "HEARTBEAT":
        mode_str = mavutil.mode_string_v10(msg)
        if mode_str:
            modes_seen.add(mode_str)

print("=" * 60)
print(f"{'MESSAGE TYPE':<25} | {'COUNT':<10} | {'APPROX RATE'}")
print("=" * 60)

duration_sec = max(counts["HEARTBEAT"], 1)
for mtype, count in counts.items():
    rate = count / duration_sec
    print(f"{mtype:<25} | {count:<10} | {rate:.1f} Hz")

print("=" * 60)
print(f"[+] Estimated Flight Duration : {duration_sec} seconds (~{duration_sec / 60:.1f} minutes)")
print(f"[+] Flight Modes Detected     : {sorted(list(modes_seen))}")
print("=" * 60)

if "GLOBAL_POSITION_INT" in sample_packet:
    g = sample_packet["GLOBAL_POSITION_INT"]
    print("\n[+] Verification of Normalized Coordinates (GLOBAL_POSITION_INT):")
    print(f"    Raw Lat/Lon      : {g.lat}, {g.lon}")
    print(f"    Normalized Lat   : {g.lat / 1e7:.7f} deg")
    print(f"    Normalized Lon   : {g.lon / 1e7:.7f} deg")
    print(f"    Relative Alt     : {g.relative_alt / 1000.0:.2f} m")
    print(f"    Velocity (Vx,Vy) : {g.vx / 100.0:.2f} m/s, {g.vy / 100.0:.2f} m/s")
    print(f"    Heading          : {g.hdg / 100.0:.1f} deg")

if "GPS_RAW_INT" in sample_packet:
    gps = sample_packet["GPS_RAW_INT"]
    print("\n[+] Verification of GPS Status (GPS_RAW_INT):")
    print(f"    GPS Fix Type     : {gps.fix_type} (3 = 3D Fix)")
    print(f"    Satellites Visible: {gps.satellites_visible}")
