from __future__ import annotations

import math
from typing import Any

from .models import MAV_AUTOPILOT_INVALID, MAV_TYPE_GCS, TelemetryUpdate, vehicle_class

MAV_MODE_FLAG_SAFETY_ARMED = 128


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _accessor(value: Any, scale: float, unknown: int | None = None) -> float | None:
    result = _number(value)
    if result is None:
        return None
    if unknown is not None and int(result) == unknown:
        return None
    return result / scale


def _mode_string(msg: Any) -> str | None:
    try:
        from pymavlink.mavutil import mode_string_v10
    except Exception:
        return None
    try:
        result = mode_string_v10(msg)
    except Exception:
        return None
    if isinstance(result, str) and result:
        return result
    return None


def _boot_ms(value: Any) -> int | None:
    result = _number(value)
    if result is None:
        return None
    return int(result)


def parse_update(msg: Any) -> TelemetryUpdate | None:
    try:
        message_type = msg.get_type()
    except Exception:
        return None

    if message_type == "GLOBAL_POSITION_INT":
        speed = None
        # vx/vy are int16_t cm/s; MAVLink marks an unknown integer field with
        # its largest value (INT16_MAX), per mavlink.io/en/guide/xml_schema.html.
        vx = _accessor(getattr(msg, "vx", None), 100.0, unknown=32767)
        vy = _accessor(getattr(msg, "vy", None), 100.0, unknown=32767)
        if vx is not None and vy is not None:
            speed = math.hypot(vx, vy)
        return TelemetryUpdate(
            msg_type=message_type,
            lat=_accessor(getattr(msg, "lat", None), 1e7),
            lon=_accessor(getattr(msg, "lon", None), 1e7),
            altitude_m=_accessor(getattr(msg, "alt", None), 1000.0),
            relative_altitude_m=_accessor(getattr(msg, "relative_alt", None), 1000.0),
            ground_speed_mps=speed,
            time_boot_ms=_boot_ms(getattr(msg, "time_boot_ms", None)),
        )

    if message_type == "GPS_RAW_INT":
        satellites = getattr(msg, "satellites_visible", None)
        satellites_value = None
        if satellites is not None:
            try:
                candidate = int(satellites)
            except (TypeError, ValueError):
                candidate = None
            if candidate is not None and candidate != 255:
                satellites_value = candidate
        fix_type = getattr(msg, "fix_type", None)
        fix_value = None
        if fix_type is not None:
            try:
                fix_value = int(fix_type)
            except (TypeError, ValueError):
                fix_value = None
        return TelemetryUpdate(
            msg_type=message_type,
            lat=_accessor(getattr(msg, "lat", None), 1e7),
            lon=_accessor(getattr(msg, "lon", None), 1e7),
            altitude_m=_accessor(getattr(msg, "alt", None), 1000.0),
            ground_speed_mps=_accessor(getattr(msg, "vel", None), 100.0, unknown=65535),
            course_over_ground_deg=_accessor(getattr(msg, "cog", None), 100.0, unknown=65535),
            fix_type=fix_value,
            satellites=satellites_value,
            eph_m=_accessor(getattr(msg, "eph", None), 100.0, unknown=65535),
            epv_m=_accessor(getattr(msg, "epv", None), 100.0, unknown=65535),
        )

    if message_type == "VFR_HUD":
        return TelemetryUpdate(
            msg_type=message_type,
            altitude_m=_number(getattr(msg, "alt", None)),
            ground_speed_mps=_number(getattr(msg, "groundspeed", None)),
        )

    if message_type == "HEARTBEAT":
        # Ground stations (e.g. MAVProxy, sysid 255, MAV_TYPE_GCS) also send
        # heartbeats. They say nothing about the aircraft's mode or armed state.
        hb_type = getattr(msg, "type", None)
        hb_autopilot = getattr(msg, "autopilot", None)
        if hb_type == MAV_TYPE_GCS or hb_autopilot == MAV_AUTOPILOT_INVALID:
            return None
        base_mode = getattr(msg, "base_mode", None)
        armed = None
        if base_mode is not None:
            try:
                armed = bool(int(base_mode) & MAV_MODE_FLAG_SAFETY_ARMED)
            except (TypeError, ValueError):
                armed = None
        return TelemetryUpdate(
            msg_type=message_type,
            mode=_mode_string(msg),
            armed=armed,
            vehicle_type=vehicle_class(hb_type),
        )

    return None
