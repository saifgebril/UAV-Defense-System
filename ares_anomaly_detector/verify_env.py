import sys
from pymavlink import mavutil

test_tlog = "/home/yassin/ardupilot/ardupilot/modules/mavlink/pymavlink/generator/swift/Tests/MAVLinkTests/Testdata/flight.tlog"

print(f"[+] Python Version: {sys.version.split()[0]}")
print(f"[+] Testing pymavlink with: {test_tlog}\n")

try:
    # Open binary telemetry log
    mlog = mavutil.mavlink_connection(test_tlog)
    
    msg_counts = {}
    sample_msgs = {}
    total_messages = 0

    # Scan the first 500 messages to inspect packet types
    for _ in range(500):
        msg = mlog.recv_match(blocking=False)
        if msg is None:
            break
        
        msg_type = msg.get_type()
        msg_counts[msg_type] = msg_counts.get(msg_type, 0) + 1
        total_messages += 1
        
        # Save one sample of interesting navigation messages
        if msg_type in ['GLOBAL_POSITION_INT', 'ATTITUDE', 'VFR_HUD', 'GPS_RAW_INT'] and msg_type not in sample_msgs:
            sample_msgs[msg_type] = msg.to_dict()

    print(f"[SUCCESS] Successfully decoded {total_messages} MAVLink messages!")
    print("\nMessage Type Frequencies in first 500 packets:")
    for mtype, count in sorted(msg_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
        print(f"  - {mtype:<25}: {count}")

    print("\nSample GPS/Attitude message fields detected:")
    for mtype, content in sample_msgs.items():
        print(f"\n--- {mtype} ---")
        # Print first 5 key-value pairs of the message
        for k in list(content.keys())[:6]:
            print(f"    {k}: {content[k]}")

except Exception as e:
    print(f"[ERROR] Failed to read MAVLink log: {e}")
    sys.exit(1)
