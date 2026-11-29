"""Build detector-style telemetry records from MAVLink messages, on the vehicle side.

Field names and units match the ground-side reader (telemetry_reader.py), so the same rule detector and
the same ML model can be used here. A record is produced on every GLOBAL_POSITION_INT, as there.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

MAV_TYPE_GCS = 6
NON_AIRCRAFT_TYPES = {6, 18, 26, 27, 30}      # GCS, onboard controller, gimbal, ADS-B, camera
ARMED_FLAG = 128                              # MAV_MODE_FLAG_SAFETY_ARMED

# ArduPlane custom_mode -> name, used only if pymavlink cannot name the mode.
PLANE_MODES = {0: "MANUAL", 1: "CIRCLE", 2: "STABILIZE", 3: "TRAINING", 4: "ACRO", 5: "FBWA", 6: "FBWB", 7: "CRUISE",
               8: "AUTOTUNE", 10: "AUTO", 11: "RTL", 12: "LOITER", 13: "TAKEOFF", 14: "AVOID_ADSB", 15: "GUIDED"}


def mode_name(msg) -> str:
    try:
        from pymavlink import mavutil
        s = mavutil.mode_string_v10(msg)
        if s and not str(s).startswith("Mode("):
            return str(s).upper()
    except Exception:
        pass
    return PLANE_MODES.get(int(getattr(msg, "custom_mode", -1)), "UNKNOWN")


def src_system(msg) -> Optional[int]:
    try:
        return int(msg.get_srcSystem())
    except Exception:
        return None


class RecordBuilder:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state: Dict[str, Any] = {
            "flight_mode": "UNKNOWN", "is_armed": False, "gps_fix_type": 0, "satellites_visible": 0, "eph": 99.99, "epv": 99.99,
            "airspeed": 0.0, "groundspeed_hud": 0.0, "climb_rate": 0.0, "throttle_pct": 0,
            "roll_deg": 0.0, "pitch_deg": 0.0, "yaw_deg": 0.0,
        }
        self.t0: Optional[float] = None
        self.last_t = 0.0
        self.have_raw = False
        self.aircraft_sysid: Optional[int] = None
        self.last_aircraft_hb: Optional[float] = None
        self.last_gcs_hb: Optional[float] = None
        self.gcs_seen = False
        self.records = 0

    def update(self, msg, now: float) -> Optional[Dict[str, Any]]:
        """Feed one message. Returns a record dict on GLOBAL_POSITION_INT, else None."""
        mtype = msg.get_type()
        if mtype == "HEARTBEAT":
            if int(getattr(msg, "type", -1)) == MAV_TYPE_GCS:
                self.last_gcs_hb, self.gcs_seen = now, True
                return None
            if int(getattr(msg, "type", -1)) in NON_AIRCRAFT_TYPES:
                return None
            sid = src_system(msg)
            if self.aircraft_sysid is None:
                self.aircraft_sysid = sid
            elif sid is not None and sid != self.aircraft_sysid:
                return None
            self.state["flight_mode"] = mode_name(msg)
            self.state["is_armed"] = bool(int(msg.base_mode) & ARMED_FLAG)
            self.last_aircraft_hb = now
            return None

        sid = src_system(msg)
        if self.aircraft_sysid is not None and sid is not None and sid != self.aircraft_sysid:
            return None                                   # telemetry from another system is ignored

        s = self.state
        if mtype == "ATTITUDE":
            s["roll_deg"] = round(math.degrees(msg.roll), 2)
            s["pitch_deg"] = round(math.degrees(msg.pitch), 2)
            s["yaw_deg"] = round((math.degrees(msg.yaw) + 360.0) % 360.0, 2)
        elif mtype == "GPS_RAW_INT":
            s["raw_lat"], s["raw_lon"] = round(msg.lat / 1e7, 7), round(msg.lon / 1e7, 7)
            s["raw_alt"], s["raw_vel"] = round(msg.alt / 1000.0, 2), round(msg.vel / 100.0, 2)
            s["raw_cog"] = round(msg.cog / 100.0, 2)
            s["gps_fix_type"], s["satellites_visible"] = int(msg.fix_type), int(msg.satellites_visible)
            s["eph"], s["epv"] = round(msg.eph / 100.0, 2), round(msg.epv / 100.0, 2)
            self.have_raw = True
        elif mtype == "VFR_HUD":
            s["airspeed"], s["groundspeed_hud"] = round(msg.airspeed, 2), round(msg.groundspeed, 2)
            s["climb_rate"], s["throttle_pct"] = round(msg.climb, 2), int(msg.throttle)
        elif mtype == "GLOBAL_POSITION_INT":
            if not self.have_raw:
                return None                               # the rules need the raw GPS too
            t = float(getattr(msg, "_timestamp", 0) or now)
            t = max(t, self.last_t)
            self.last_t = t
            if self.t0 is None:
                self.t0 = t
            s["timestamp"], s["relative_time_sec"] = round(t, 4), round(t - self.t0, 2)
            s["lat"], s["lon"] = round(msg.lat / 1e7, 7), round(msg.lon / 1e7, 7)
            s["alt_msl"], s["alt_relative"] = round(msg.alt / 1000.0, 2), round(msg.relative_alt / 1000.0, 2)
            s["vx"], s["vy"], s["vz"] = round(msg.vx / 100.0, 2), round(msg.vy / 100.0, 2), round(msg.vz / 100.0, 2)
            s["heading"] = round(msg.hdg / 100.0, 2)
            s["groundspeed_fused"] = round(math.hypot(s["vx"], s["vy"]), 2)
            self.records += 1
            return dict(s)
        return None
