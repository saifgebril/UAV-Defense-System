"""Write small, real, timestamped MAVLink .tlog files for replay tests."""
from __future__ import annotations

import struct
from pathlib import Path

from pymavlink.dialects.v20 import ardupilotmega as mavlink2


class TlogBuilder:
    def __init__(self, path: Path, *, start_ts: float = 1_800_000_000.0, sysid: int = 1) -> None:
        self.path = path
        self.ts = start_ts
        self._file = open(path, "wb")
        self._mav = mavlink2.MAVLink(None, srcSystem=sysid, srcComponent=1)
        self._gcs = mavlink2.MAVLink(None, srcSystem=255, srcComponent=190)

    def _write(self, mav, message) -> None:
        data = message.pack(mav)
        self._file.write(struct.pack(">Q", int(self.ts * 1e6)) + data)

    def heartbeat(self, *, armed: bool = True, vehicle_type: int = 1, custom_mode: int = 11) -> None:
        base = 128 if armed else 0
        self._write(self._mav, self._mav.heartbeat_encode(vehicle_type, 3, base, custom_mode, 4, 3))

    def gcs_heartbeat(self) -> None:
        # MAVProxy / Mission Planner: MAV_TYPE_GCS, MAV_AUTOPILOT_INVALID, base_mode 0
        self._write(self._gcs, self._gcs.heartbeat_encode(6, 8, 0, 0, 4, 3))

    def gps_raw(self, lat: float, lon: float, *, fix: int = 3, sats: int = 10) -> None:
        self._write(self._mav, self._mav.gps_raw_int_encode(
            int(self.ts * 1e6), fix, int(lat * 1e7), int(lon * 1e7), 50_000, 120, 180, 2000, 9000, sats))

    def position(self, lat: float, lon: float, *, boot_ms: int = 0, rel_alt_m: float = 60.0,
                 vx: float = 20.0, vy: float = 0.0) -> None:
        self._write(self._mav, self._mav.global_position_int_encode(
            boot_ms, int(lat * 1e7), int(lon * 1e7), 100_000, int(rel_alt_m * 1000),
            int(vx * 100), int(vy * 100), 0, 9000))

    def vfr(self, *, airspeed: float = 21.0, groundspeed: float = 20.0) -> None:
        self._write(self._mav, self._mav.vfr_hud_encode(airspeed, groundspeed, 90, 50, 60.0, 0.0))

    def frame(self, lat: float, lon: float, *, dt: float = 0.25, **kw) -> None:
        """One telemetry frame (GPS raw + fused position + HUD), then advance time."""
        self.gps_raw(lat, lon, **{k: v for k, v in kw.items() if k in ("fix", "sats")})
        self.position(lat, lon, **{k: v for k, v in kw.items() if k in ("boot_ms", "rel_alt_m", "vx", "vy")})
        self.vfr()
        self.ts += dt

    def advance(self, seconds: float) -> None:
        self.ts += seconds

    def close(self) -> Path:
        self._file.close()
        return self.path
