#!/usr/bin/env python3
"""
ARES Disruptor - Flight Telemetry Visualizer
Generates multi-panel baseline kinematic plots from extracted CSV flight data.
"""

import os
import csv
import matplotlib.pyplot as plt

CSV_PATH = "/home/yassin/ares_anomaly_detector/data/processed/normal_flight_01.csv"
OUT_PLOT = "/home/yassin/ares_anomaly_detector/data/processed/normal_flight_01_profile.png"

# Read columns into lists using standard library
t, lat, lon, alt_rel = [], [], [], []
airspeed, groundspeed = [], []
roll, pitch = [], []
modes = []

with open(CSV_PATH, 'r') as f:
    reader = csv.DictReader(f)
    for row in reader:
        t.append(float(row['relative_time_sec']))
        lat.append(float(row['lat']))
        lon.append(float(row['lon']))
        alt_rel.append(float(row['alt_relative']))
        airspeed.append(float(row['airspeed']))
        groundspeed.append(float(row['groundspeed_fused']))
        roll.append(float(row['roll_deg']))
        pitch.append(float(row['pitch_deg']))
        modes.append(row['flight_mode'])

fig, axs = plt.subplots(2, 2, figsize=(15, 10))
plt.subplots_adjust(hspace=0.3, wspace=0.25)

# 1. 2D Trajectory
axs[0, 0].plot(lon, lat, 'b-', label='Fused GPS Trajectory', linewidth=1.5)
axs[0, 0].plot(lon[0], lat[0], 'go', markersize=8, label='Start')
axs[0, 0].plot(lon[-1], lat[-1], 'rs', markersize=8, label='End')
axs[0, 0].set_title("1. Aircraft 2D Trajectory (Lat/Lon)", fontsize=12, fontweight='bold')
axs[0, 0].set_xlabel("Longitude (deg)")
axs[0, 0].set_ylabel("Latitude (deg)")
axs[0, 0].grid(True, linestyle='--', alpha=0.6)
axs[0, 0].legend()

# 2. Altitude Profile
axs[0, 1].plot(t, alt_rel, 'g-', label='Relative Altitude (m)', linewidth=1.5)
axs[0, 1].set_title("2. Altitude vs. Time", fontsize=12, fontweight='bold')
axs[0, 1].set_xlabel("Flight Time (sec)")
axs[0, 1].set_ylabel("Altitude Above Home (m)")
axs[0, 1].grid(True, linestyle='--', alpha=0.6)
axs[0, 1].legend()

# 3. Speed Comparison (Airspeed vs Groundspeed)
axs[1, 0].plot(t, airspeed, 'r-', label='Airspeed (Pitot)', alpha=0.8)
axs[1, 0].plot(t, groundspeed, 'b--', label='Groundspeed (GPS)', alpha=0.8)
axs[1, 0].set_title("3. Velocity Consistency (Airspeed vs. Groundspeed)", fontsize=12, fontweight='bold')
axs[1, 0].set_xlabel("Flight Time (sec)")
axs[1, 0].set_ylabel("Speed (m/s)")
axs[1, 0].grid(True, linestyle='--', alpha=0.6)
axs[1, 0].legend()

# 4. Attitude Dynamics (Roll & Pitch)
axs[1, 1].plot(t, roll, 'c-', label='Roll Angle (deg)', alpha=0.8)
axs[1, 1].plot(t, pitch, 'm-', label='Pitch Angle (deg)', alpha=0.8)
axs[1, 1].set_title("4. Attitude Angles (Roll / Pitch)", fontsize=12, fontweight='bold')
axs[1, 1].set_xlabel("Flight Time (sec)")
axs[1, 1].set_ylabel("Angle (deg)")
axs[1, 1].grid(True, linestyle='--', alpha=0.6)
axs[1, 1].legend()

plt.suptitle("ARES Disruptor - Normal Flight Kinematic Baseline (ArduPlane SITL)", fontsize=15, fontweight='bold')
plt.savefig(OUT_PLOT, dpi=200, bbox_inches='tight')
print(f"[SUCCESS] Kinematic plot generated: {OUT_PLOT}")
