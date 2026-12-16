"""Turn one telemetry record into a small vector of *consistency* features.

We do not feed raw lat/lon/altitude. A GPS attack shows up as sources that stop agreeing
(raw GPS vs EKF, GPS motion vs reported speed, GPS health), so those are the features.
Works on CSV rows (strings) and on telemetry-feed records (same field names).
Roll/pitch are NOT used: the live feed does not carry them yet.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Dict, Optional

FEATURES = [
    "gps_ekf_div_m",        # raw GPS vs fused EKF position distance (R5-like)
    "implied_minus_gs",     # |speed implied by raw GPS steps - groundspeed| (R1-like)
    "chord_minus_gs",       # |5 s GPS displacement speed - mean groundspeed in that window| (R6-like, slow drift)
    "airspeed_gs_delta",    # |airspeed - groundspeed| (R2-like)
    "alt_gps_minus_ekf",    # |raw GPS altitude - EKF altitude| (R4-like)
    "eph",                  # GPS horizontal accuracy (R3-like)
    "satellites",           # satellites in view (R3-like)
    "fix_type",             # GPS fix type (R3-like)
]

_R = 6371000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * _R * math.asin(min(1.0, math.sqrt(a)))


def _num(row: Dict[str, Any], *names: str, default: Optional[float] = None) -> Optional[float]:
    for n in names:
        v = row.get(n)
        if v is None or v == "":
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            return f
    return default


def _armed(row: Dict[str, Any]) -> bool:
    v = row.get("is_armed", row.get("armed"))
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes")
    return bool(v)


class FeatureExtractor:
    """Stateful: call update(row) once per record, in time order."""

    def __init__(self, window_s: float = 5.0, cold_start_s: float = 10.0, min_airborne_alt_m: float = 5.0,
                 min_disp_m: float = 0.3, min_dt_s: float = 0.05):
        self.window_s, self.cold_start_s = window_s, cold_start_s
        self.min_alt, self.min_disp, self.min_dt = min_airborne_alt_m, min_disp_m, min_dt_s
        self.reset()

    def reset(self) -> None:
        self._t_flying: Optional[float] = None
        self._last_t: Optional[float] = None
        self._prev: Optional[tuple] = None        # (t, lat, lon) of last *new* raw fix
        self._implied = 0.0
        self._win: deque = deque()

    def update(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return {'t', 'airborne', 'x': [..8 floats..]} or None if the record is unusable."""
        t = _num(row, "relative_time_sec", "timestamp")
        lat, lon = _num(row, "lat"), _num(row, "lon")
        rlat, rlon = _num(row, "raw_lat"), _num(row, "raw_lon")
        if t is None or None in (lat, lon, rlat, rlon):
            return None
        if self._last_t is not None and t <= self._last_t:
            return None
        self._last_t = t
        gs = _num(row, "groundspeed_fused", "groundspeed", default=0.0)

        if self._prev is None:
            self._prev = (t, rlat, rlon)
        else:
            pt, plat, plon = self._prev
            d, dt = haversine_m(plat, plon, rlat, rlon), t - pt
            if d >= self.min_disp and dt >= self.min_dt:
                self._implied = d / dt
                self._prev = (t, rlat, rlon)

        self._win.append((t, rlat, rlon, gs))
        while self._win and t - self._win[0][0] > self.window_s:
            self._win.popleft()
        chord_dev = 0.0
        if len(self._win) >= 8 and (t - self._win[0][0]) >= 3.0:
            t0, la0, lo0, _ = self._win[0]
            chord = haversine_m(la0, lo0, rlat, rlon) / (t - t0)
            # Compare with the MEAN groundspeed over the same window, not the current one:
            # otherwise every acceleration (takeoff) looks like drift.
            gs_mean = sum(w[3] for w in self._win) / len(self._win)
            chord_dev = abs(chord - gs_mean)

        airspeed = _num(row, "airspeed", default=gs)
        gs_hud = _num(row, "groundspeed_hud", default=gs)
        alt_rel = _num(row, "alt_relative", "alt", default=0.0)
        raw_alt, alt_msl = _num(row, "raw_alt"), _num(row, "alt_msl")
        x = [
            haversine_m(lat, lon, rlat, rlon),
            abs(self._implied - gs),
            chord_dev,
            abs(airspeed - gs_hud),
            abs(raw_alt - alt_msl) if (raw_alt is not None and alt_msl is not None) else 0.0,
            _num(row, "eph", default=0.0),
            _num(row, "satellites_visible", "satellites", default=0.0),
            _num(row, "gps_fix_type", default=0.0),
        ]
        flying = _armed(row) and alt_rel >= self.min_alt
        if not flying:
            self._t_flying = None
        elif self._t_flying is None:
            self._t_flying = t
        airborne = flying and (t - self._t_flying) >= self.cold_start_s
        return {"t": t, "airborne": airborne, "x": x}
