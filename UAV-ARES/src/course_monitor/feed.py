"""Unified telemetry feed for the demo pipeline.

One flat JSON record per new ``GLOBAL_POSITION_INT`` message (about 4-5 per second
on ArduPlane SITL). The same record is meant to be read by

* the anomaly detector (``ares_anomaly_detector``): the field names match the
  columns of its CSV (``raw_lat``, ``raw_lon``, ``lat``, ``lon``, ``alt_relative``,
  ``airspeed``, ``groundspeed_fused``, ``gps_fix_type``, ``satellites_visible``,
  ``eph``, ``is_armed``, ``flight_mode``, ``relative_time_sec`` ...), so
  ``AnomalyDetector.process_frame(record)`` works on it directly;
* the backend API / dashboard: the fields planned for the telemetry JSON
  (``timestamp``, ``vehicle_type``, ``lat``, ``lon``, ``alt``, ``groundspeed``,
  ``heading``, ``gps_fix_type``, ``satellites``, ``flight_mode``, ``armed``) are
  present under those names as well.

Unlike the detector's offline CSV, rows with a poor GPS fix are **not** dropped,
otherwise a jamming attack (fix type falls to 1) would be invisible to the
detector.

The feed only ever *reads* MAVLink; it never sends anything.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .models import MAV_AUTOPILOT_INVALID, MAV_TYPE_GCS, vehicle_class

SCHEMA = "ares.telemetry/1"
BARO_CAL_MAX_GPS_GAP_M = 10.0  # calibrate the baro only once EKF and GPS altitude agree within this
MAV_MODE_FLAG_SAFETY_ARMED = 128


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _scaled(value: Any, scale: float, unknown: int | None = None, digits: int = 2) -> float | None:
    result = _num(value)
    if result is None:
        return None
    if unknown is not None and int(result) == unknown:
        return None
    return round(result / scale, digits)


def pressure_altitude_m(press_abs_hpa: float) -> float:
    """ISA pressure altitude in metres for an absolute pressure in hPa."""
    return 44330.0 * (1.0 - (press_abs_hpa / 1013.25) ** 0.190295)


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class TelemetryFeed:
    """Keeps the latest value of each message type and emits merged records."""

    def __init__(
        self,
        directory: Path | None,
        *,
        wall_clock: Callable[[], datetime] | None = None,
        run_stamp: str | None = None,
        system_id: int | None = None,
    ) -> None:
        self._wall_clock = wall_clock or (lambda: datetime.now(timezone.utc))
        self._system_id = system_id
        self._directory = directory
        self._jsonl = None
        self._latest_path: Path | None = None
        self.jsonl_path: Path | None = None
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            stamp = run_stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
            self.jsonl_path = directory / f"telemetry_feed_{stamp}.jsonl"
            self._latest_path = directory / "latest_telemetry.json"
            self._jsonl = open(self.jsonl_path, "w", encoding="utf-8")

        self._first_ts: float | None = None
        self.records_written = 0
        self._have_heartbeat = False
        self._have_gps = False
        self._have_vfr = False

        # HEARTBEAT
        self.vehicle_type: str | None = None
        self.sysid: int | None = None
        self.flight_mode = "UNKNOWN"
        self.armed = False
        # GPS_RAW_INT
        self._gps: dict[str, Any] = {k: None for k in (
            "raw_lat", "raw_lon", "raw_alt", "raw_vel", "raw_cog",
            "gps_fix_type", "satellites_visible", "eph", "epv")}
        self._gps_ts: float | None = None
        # GLOBAL_POSITION_INT
        self._pos: dict[str, Any] = {}
        self._pos_ts: float | None = None
        # VFR_HUD
        self._vfr: dict[str, Any] = {k: None for k in (
            "airspeed", "groundspeed_hud", "climb_rate", "throttle_pct")}
        # ATTITUDE
        self._att: dict[str, Any] = {k: None for k in ("roll_deg", "pitch_deg", "yaw_deg")}
        # SCALED_PRESSURE: calibrated once per run against the first known alt_msl, never again
        self._baro_offset: float | None = None
        self._baro_alt: float | None = None
        # MISSION_CURRENT / NAV_CONTROLLER_OUTPUT
        self.mission_seq: int | None = None
        self._nav: dict[str, Any] = {}

    # -- state ------------------------------------------------------------------
    def _stamp(self, msg: Any) -> float:
        value = _num(getattr(msg, "_timestamp", None))
        if value is not None and value > 0:
            return value
        return self._wall_clock().timestamp()

    def update(self, msg: Any) -> bool:
        """Absorb one MAVLink message. Returns True when a new record can be built."""
        try:
            kind = msg.get_type()
        except Exception:
            return False

        if kind == "HEARTBEAT":
            if getattr(msg, "type", None) == MAV_TYPE_GCS or getattr(msg, "autopilot", None) == MAV_AUTOPILOT_INVALID:
                return False
            self._have_heartbeat = True
            self.vehicle_type = vehicle_class(getattr(msg, "type", None))
            getter = getattr(msg, "get_srcSystem", None)
            if getter is not None:
                try:
                    self.sysid = int(getter())
                except Exception:
                    pass
            base_mode = _num(getattr(msg, "base_mode", None))
            if base_mode is not None:
                self.armed = bool(int(base_mode) & MAV_MODE_FLAG_SAFETY_ARMED)
            try:
                from pymavlink.mavutil import mode_string_v10

                mode = mode_string_v10(msg)
                if isinstance(mode, str) and mode:
                    self.flight_mode = mode
            except Exception:
                pass
            return False

        if kind == "GPS_RAW_INT":
            self._have_gps = True
            self._gps_ts = self._stamp(msg)
            self._gps = {
                "raw_lat": _scaled(getattr(msg, "lat", None), 1e7, digits=7),
                "raw_lon": _scaled(getattr(msg, "lon", None), 1e7, digits=7),
                "raw_alt": _scaled(getattr(msg, "alt", None), 1000.0),
                "raw_vel": _scaled(getattr(msg, "vel", None), 100.0, unknown=65535),
                "raw_cog": _scaled(getattr(msg, "cog", None), 100.0, unknown=65535),
                "gps_fix_type": _num(getattr(msg, "fix_type", None)),
                "satellites_visible": _num(getattr(msg, "satellites_visible", None)),
                "eph": _scaled(getattr(msg, "eph", None), 100.0, unknown=65535),
                "epv": _scaled(getattr(msg, "epv", None), 100.0, unknown=65535),
            }
            for key in ("gps_fix_type", "satellites_visible"):
                if self._gps[key] is not None:
                    self._gps[key] = int(self._gps[key])
            if self._gps["satellites_visible"] == 255:  # MAVLink "unknown"
                self._gps["satellites_visible"] = None
            return False

        if kind == "VFR_HUD":
            self._have_vfr = True
            self._vfr = {
                "airspeed": _num(getattr(msg, "airspeed", None)),
                "groundspeed_hud": _num(getattr(msg, "groundspeed", None)),
                "climb_rate": _num(getattr(msg, "climb", None)),
                "throttle_pct": _num(getattr(msg, "throttle", None)),
            }
            for key, value in list(self._vfr.items()):
                if value is not None:
                    self._vfr[key] = round(value, 2)
            return False

        if kind == "ATTITUDE":
            roll, pitch, yaw = (_num(getattr(msg, n, None)) for n in ("roll", "pitch", "yaw"))
            self._att = {
                "roll_deg": None if roll is None else round(math.degrees(roll), 2),
                "pitch_deg": None if pitch is None else round(math.degrees(pitch), 2),
                "yaw_deg": None if yaw is None else round((math.degrees(yaw) + 360.0) % 360.0, 2),
            }
            return False

        if kind == "SCALED_PRESSURE":
            press = _num(getattr(msg, "press_abs", None))
            if press is None or press <= 0:
                return False
            h = pressure_altitude_m(press)
            alt_msl = self._pos.get("alt_msl")
            # Before a 3D fix the autopilot reports alt_msl = 0 at lat/lon 0: calibrating then gave a
            # baro off by the whole field elevation (SITL: 584 m) and R4 fired all flight.
            # SITL also sets lat/lon a moment before the EKF altitude origin (alt_msl ~0 at a 3D fix), so the
            # EKF altitude must also agree with the GPS altitude before it is trusted.
            raw_alt = self._gps.get("raw_alt")
            position_known = (
                (self._gps.get("gps_fix_type") or 0) >= 3
                and self._pos.get("lat") not in (None, 0) and self._pos.get("lon") not in (None, 0)
                and alt_msl is not None and raw_alt is not None and abs(alt_msl - raw_alt) <= BARO_CAL_MAX_GPS_GAP_M
            )
            if self._baro_offset is None and alt_msl is not None and position_known:
                self._baro_offset = alt_msl - h
            self._baro_alt = None if self._baro_offset is None else round(h + self._baro_offset, 2)
            return False

        if kind == "MISSION_CURRENT":
            seq = _num(getattr(msg, "seq", None))
            self.mission_seq = int(seq) if seq is not None else None
            return False

        if kind == "NAV_CONTROLLER_OUTPUT":
            self._nav = {
                "nav_wp_dist_m": _num(getattr(msg, "wp_dist", None)),
                "nav_xtrack_error_m": _num(getattr(msg, "xtrack_error", None)),
            }
            if self._nav["nav_xtrack_error_m"] is not None:
                self._nav["nav_xtrack_error_m"] = round(self._nav["nav_xtrack_error_m"], 2)
            return False

        if kind == "GLOBAL_POSITION_INT":
            self._pos_ts = self._stamp(msg)
            vx = _scaled(getattr(msg, "vx", None), 100.0, unknown=32767)
            vy = _scaled(getattr(msg, "vy", None), 100.0, unknown=32767)
            self._pos = {
                "time_boot_ms": (int(_num(getattr(msg, "time_boot_ms", None))) if _num(getattr(msg, "time_boot_ms", None)) is not None else None),
                "lat": _scaled(getattr(msg, "lat", None), 1e7, digits=7),
                "lon": _scaled(getattr(msg, "lon", None), 1e7, digits=7),
                "alt_msl": _scaled(getattr(msg, "alt", None), 1000.0),
                "alt_relative": _scaled(getattr(msg, "relative_alt", None), 1000.0),
                "vx": vx,
                "vy": vy,
                "vz": _scaled(getattr(msg, "vz", None), 100.0, unknown=32767),
                "heading": _scaled(getattr(msg, "hdg", None), 100.0, unknown=65535),
                "groundspeed_fused": round(math.hypot(vx, vy), 2) if vx is not None and vy is not None else None,
            }
            return self._ready()
        return False

    def _ready(self) -> bool:
        # A record is only useful once every source it merges has been seen at least
        # once; otherwise the first rows would miss mandatory detector fields.
        return self._have_heartbeat and self._have_gps and self._have_vfr

    # -- records ----------------------------------------------------------------
    def build_record(self, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if self._pos_ts is None or not self._ready():
            return None
        ts = self._pos_ts
        if self._first_ts is None:
            self._first_ts = ts
        gps_age = round(max(0.0, ts - self._gps_ts), 2) if self._gps_ts is not None else None
        armed = bool(self.armed)
        record: dict[str, Any] = {
            "schema": SCHEMA,
            "timestamp": round(ts, 4),
            "timestamp_utc": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "relative_time_sec": round(ts - self._first_ts, 2),
            "time_boot_ms": self._pos.get("time_boot_ms"),
            "vehicle_type": self.vehicle_type,
            "sysid": self.sysid,
            "flight_mode": self.flight_mode,
            "is_armed": int(armed),
            "armed": armed,
        }
        record.update({k: self._pos.get(k) for k in (
            "lat", "lon", "alt_msl", "alt_relative", "vx", "vy", "vz", "heading", "groundspeed_fused")})
        record.update(self._gps)
        record["raw_gps_age_s"] = gps_age
        record.update(self._vfr)
        record.update(self._att)
        record["baro_alt"] = self._baro_alt
        record["mission_seq"] = self.mission_seq
        record.update({"nav_wp_dist_m": None, "nav_xtrack_error_m": None})
        record.update(self._nav)  # only present once the autopilot sends NAV_CONTROLLER_OUTPUT
        # Names planned for the dashboard / API JSON (aliases of the fields above).
        record["alt"] = record["alt_relative"]
        record["groundspeed"] = record["groundspeed_fused"]
        record["satellites"] = record["satellites_visible"]
        if extra:
            record.update(extra)
        return record

    def write(self, record: dict[str, Any]) -> None:
        self.records_written += 1
        if self._jsonl is None:
            return
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        self._jsonl.write(line + "\n")
        self._jsonl.flush()
        if self._latest_path is not None:
            _write_atomic(self._latest_path, line + "\n")

    def close(self) -> None:
        if self._jsonl is not None:
            try:
                self._jsonl.close()
            finally:
                self._jsonl = None
