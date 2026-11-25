import sys
from pathlib import Path
from pymavlink import mavutil

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_TLOG = BASE_DIR / "data" / "raw" / "normal_flight_01.tlog"
test_tlog = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TLOG

print(f"[+] Python Version: {sys.version.split()[0]}")
print(f"[+] Testing pymavlink with: {test_tlog}\n")

if not test_tlog.exists():
    print(f"[ERROR] Telemetry log not found: {test_tlog}")
    print("Usage: python3 verify_env.py [path/to/flight.tlog]")
    sys.exit(1)

try:
    mlog = mavutil.mavlink_connection(str(test_tlog))

    msg_counts = {}
    sample_msgs = {}
    total_messages = 0

    for _ in range(500):
        msg = mlog.recv_match(blocking=False)
        if msg is None:
            break

        msg_type = msg.get_type()
        msg_counts[msg_type] = msg_counts.get(msg_type, 0) + 1
        total_messages += 1

        if msg_type in ["GLOBAL_POSITION_INT", "ATTITUDE", "VFR_HUD", "GPS_RAW_INT"] and msg_type not in sample_msgs:
            sample_msgs[msg_type] = msg.to_dict()

    print(f"[SUCCESS] Successfully decoded {total_messages} MAVLink messages!")
    print("\nMessage Type Frequencies in first 500 packets:")
    for mtype, count in sorted(msg_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
        print(f"  - {mtype:<25}: {count}")

    print("\nSample GPS/Attitude message fields detected:")
    for mtype, content in sample_msgs.items():
        print(f"\n--- {mtype} ---")
        for k in list(content.keys())[:6]:
            print(f"    {k}: {content[k]}")

except Exception as e:
    print(f"[ERROR] Failed to read MAVLink log: {e}")
    sys.exit(1)
