"""
ARES Disruptor - Anomaly Detection Engine
Evaluates streaming UAV telemetry against kinematic & cyber-physical rules.
Loads thresholds dynamically from thresholds/{vehicle_type}.yaml.
"""

import math
from collections import deque
from pathlib import Path
from typing import Dict, Any, List, Optional
import yaml
from alert_generator import AlertManager, AlertSeverity, Alert

BASE_DIR = Path(__file__).resolve().parent.parent


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (math.sin(delta_phi / 2.0) ** 2 +
         math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c


def ne_offset_m(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple:
    """North/East displacement (metres) from point 1 to point 2 (equirectangular).

    Returns (d_north, d_east). Valid for the short, local displacements seen
    between consecutive telemetry frames. Used by R6 to dead-reckon GPS motion
    against the EKF velocity vector (vx = north, vy = east)."""
    R = 6371000.0
    d_north = math.radians(lat2 - lat1) * R
    d_east = math.radians(lon2 - lon1) * R * math.cos(math.radians((lat1 + lat2) / 2.0))
    return d_north, d_east


def load_thresholds(vehicle_type: str = "plane", config_dir: Optional[Path] = None) -> Dict[str, Any]:
    cfg_dir = config_dir or (BASE_DIR / "thresholds")
    cfg_file = cfg_dir / f"{vehicle_type}.yaml"
    if not cfg_file.exists():
        raise FileNotFoundError(f"Threshold config file not found: {cfg_file}")

    with open(cfg_file, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class SchemaAdapter:
    ALIASES = {
        "time": ["relative_time_sec", "timestamp_s", "time_sec", "timestamp"],
        "raw_lat": ["raw_lat", "gps_lat", "lat_raw"],
        "raw_lon": ["raw_lon", "gps_lon", "lon_raw"],
        "fused_lat": ["lat", "fused_lat", "pos_lat"],
        "fused_lon": ["lon", "fused_lon", "pos_lon"],
        "alt_rel": ["alt_relative", "pos_rel_alt_m", "relative_alt", "alt_rel_m"],
        "airspeed": ["airspeed", "vfr_airspeed_mps", "airspeed_mps"],
        "groundspeed": ["groundspeed_fused", "vfr_groundspeed_mps", "groundspeed_mps", "groundspeed"],
        "flight_mode": ["flight_mode", "mode", "custom_mode"],
        "is_armed": ["is_armed", "armed"],
        "fix_type": ["fix_type", "gps_fix_type"],
        "satellites": ["satellites_visible", "satellites", "gps_satellites_visible"],
        "eph": ["eph", "gps_eph", "hdop"],
        "gps_alt": ["raw_alt", "gps_alt_m", "gps_alt"],
        "baro_alt": ["baro_alt", "baro_alt_m", "alt_msl"],
        "roll_deg": ["roll_deg", "roll"],
        "pitch_deg": ["pitch_deg", "pitch"],
        "vx": ["vx", "vel_north_mps", "vn"],
        "vy": ["vy", "vel_east_mps", "ve"],
        "raw_gps_age": ["raw_gps_age_s", "gps_age_s"],
        # GPS receiver's own sample time (GPS_RAW_INT.time_usec / 1e6). Lets R1 time GPS
        # steps exactly; arrival times repeat and skip samples (two 5 Hz streams beat).
        "raw_gps_time": ["raw_gps_time_s", "gps_time_s"],
        "yaw_deg": ["yaw_deg", "yaw", "heading"],
    }

    @staticmethod
    def _present(row: Dict[str, Any], key: str) -> bool:
        # The live monitor writes JSON null (None) for "unknown"; CSVs use "".
        return key in row and row[key] is not None and row[key] != ""

    @classmethod
    def extract_optional(cls, row: Dict[str, Any], canonical_name: str) -> Optional[float]:
        """Value of the first usable alias, or None if absent, null, unparsable,
        NaN or infinite. Unknown inputs stay unknown instead of becoming 0."""
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if cls._present(row, a):
                try:
                    v = float(row[a])
                except (ValueError, TypeError):
                    continue
                if math.isfinite(v):
                    return v
        return None

    @classmethod
    def extract_float(cls, row: Dict[str, Any], canonical_name: str, default: Optional[float] = None) -> float:
        v = cls.extract_optional(row, canonical_name)
        if v is not None:
            return v
        if default is not None:
            return default
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        raise KeyError(f"Mandatory field '{canonical_name}' not found. Checked: {aliases}")

    @classmethod
    def extract_str(cls, row: Dict[str, Any], canonical_name: str, default: str = "UNKNOWN") -> str:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if cls._present(row, a):
                return str(row[a]).strip()
        return default

    @classmethod
    def has_field(cls, row: Dict[str, Any], canonical_name: str) -> bool:
        """True if any alias for this canonical field holds a usable number.
        Used so rules (e.g. R6 held-offset) can stand down when the live feed
        does not yet carry a required channel, instead of reading a 0 default."""
        return cls.extract_optional(row, canonical_name) is not None

    @classmethod
    def extract_bool_int(cls, row: Dict[str, Any], canonical_name: str, default: int = 0) -> int:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if cls._present(row, a):
                v = str(row[a]).strip().lower()
                return 1 if v in ("1", "true", "yes") else 0
        return default


class InvalidFrameError(ValueError):
    """A frame the detector cannot use at all (no usable timestamp).
    Raised, not swallowed, so callers count it as a frame error (audit D-05)."""


def valid_position(lat: Optional[float], lon: Optional[float]) -> bool:
    """A usable position: both known, in range, and not the (0, 0) value an
    autopilot reports when it has no fix (audit D-03)."""
    if lat is None or lon is None:
        return False
    if abs(lat) > 90.0 or abs(lon) > 180.0:
        return False
    return not (lat == 0.0 and lon == 0.0)


class RuleState:
    def __init__(self, persistence_required: int = 2, clearance_required: int = 5):
        self.persistence_required = persistence_required
        self.clearance_required = clearance_required
        self.violation_count = 0
        self.normal_count = 0
        self.is_active = False


class AnomalyDetector:
    def __init__(self, vehicle_type: str = "plane", alert_manager: Optional[AlertManager] = None):
        self.cfg = load_thresholds(vehicle_type)
        self.alert_mgr = alert_manager or AlertManager(heartbeat_interval_s=3.0)
        
        self.start_time_s: Optional[float] = None
        self.alt_hist: deque = deque()   # (t, alt_rel) for the R4 windowed vertical rate
        self.last_time_s: Optional[float] = None
        self.last_gps_pos: Optional[tuple] = None
        self.last_gps_time_s: Optional[float] = None
        self.last_alt_rel: Optional[float] = None
        self.last_alt_time_s: Optional[float] = None

        self.drift_window = deque()
        self.drift_window_s = float(self.cfg["R6_DRIFT"]["window_duration_s"])

        # R6 held-offset latch: cumulative GPS-vs-dead-reckoning position gap (metres,
        # north/east). The injector shifts GPS position but not the EKF velocity, so a
        # held spoof keeps this gap large long after the drift *rate* has settled.
        self.r6_gap_n = 0.0
        self.r6_gap_e = 0.0
        self.r6_prev_raw = None
        self.r6_prev_t = None

        self.last_gps_sample_t: Optional[float] = None   # GPS receiver time of last_gps_pos
        self.airborne_since: Optional[float] = None      # V-2: take-off cold start reference
        self.wind_est: Optional[tuple] = None             # R2: slowly tracked wind (north, east) m/s

        # Counts of frames where an input was unusable; callers may surface these.
        self.input_issues: Dict[str, int] = {
            "invalid_time": 0,
            "time_backwards": 0,
            "feed_gap": 0,
            "no_raw_position": 0,
            "stale_raw_gps": 0,
            "no_fused_position": 0,
            "gps_health_unknown": 0,
        }

        # Initialize Rule States from YAML
        self.rule_states = {
            "R1_KINEMATIC": RuleState(
                persistence_required=int(self.cfg["R1_KINEMATIC"]["persistence"]),
                clearance_required=int(self.cfg["R1_KINEMATIC"]["clearance"]),
            ),
            "R2_SPEED_DELTA": RuleState(
                persistence_required=int(self.cfg["R2_SPEED_DELTA"]["persistence"]),
                clearance_required=int(self.cfg["R2_SPEED_DELTA"]["clearance"]),
            ),
            "R3_GPS_HEALTH": RuleState(
                persistence_required=int(self.cfg["R3_GPS_HEALTH"]["persistence"]),
                clearance_required=int(self.cfg["R3_GPS_HEALTH"]["clearance"]),
            ),
            "R5_GPS_EKF_DIV": RuleState(
                persistence_required=int(self.cfg["R5_GPS_EKF_DIV"]["persistence"]),
                clearance_required=int(self.cfg["R5_GPS_EKF_DIV"]["clearance"]),
            ),
            "R6_DRIFT": RuleState(persistence_required=int(self.cfg["R6_DRIFT"]["persistence"]), clearance_required=int(self.cfg["R6_DRIFT"]["clearance"])),
            "R4_VERTICAL": RuleState(persistence_required=int(self.cfg["R4_VERTICAL"]["persistence"]), clearance_required=int(self.cfg["R4_VERTICAL"]["clearance"])),
            "R7_ATTITUDE": RuleState(persistence_required=int(self.cfg["R7_ATTITUDE"]["persistence"]), clearance_required=int(self.cfg["R7_ATTITUDE"]["clearance"])),
        }

    AERO_RULES = ("R1_KINEMATIC", "R2_SPEED_DELTA", "R6_DRIFT", "R7_ATTITUDE")

    def _update_gps_ref(self, lat: float, lon: float, t: float, gps_time: Optional[float]) -> None:
        self.last_gps_pos = (lat, lon)
        self.last_gps_time_s = t
        self.last_gps_sample_t = gps_time

    def _reset_kinematic_refs(self) -> None:
        """Forget every time-based reference (time base stepped backwards, or a feed gap)."""
        self.last_gps_pos = None
        self.last_gps_time_s = None
        self.last_gps_sample_t = None
        self.last_alt_rel = None
        self.last_alt_time_s = None
        self.alt_hist.clear()
        self.drift_window.clear()
        self.r6_prev_raw = None
        self.r6_prev_t = None
        self.wind_est = None

    def process_frame(self, row: Dict[str, Any]) -> List[Alert]:
        emitted_alerts: List[Alert] = []

        guards = self.cfg["guards"]
        r3_cfg = self.cfg["R3_GPS_HEALTH"]

        # D-05: a frame with no usable time (missing, null, NaN, inf) is rejected loudly.
        t_opt = SchemaAdapter.extract_optional(row, "time")
        if t_opt is None:
            self.input_issues["invalid_time"] += 1
            raise InvalidFrameError("frame has no usable timestamp (missing, null, NaN or inf)")
        t_current = t_opt

        # D-01/D-03/D-04: positions may be unknown. Rules that need them skip the
        # frame instead of the whole frame failing; R3 still runs.
        raw_lat = SchemaAdapter.extract_optional(row, "raw_lat")
        raw_lon = SchemaAdapter.extract_optional(row, "raw_lon")
        fused_lat = SchemaAdapter.extract_optional(row, "fused_lat")
        fused_lon = SchemaAdapter.extract_optional(row, "fused_lon")
        raw_gps_age = SchemaAdapter.extract_optional(row, "raw_gps_age")
        max_age = float(guards.get("max_raw_gps_age_s", 2.0))
        raw_gps_stale = raw_gps_age is not None and raw_gps_age > max_age
        raw_pos_known = valid_position(raw_lat, raw_lon)
        raw_ok = raw_pos_known and not raw_gps_stale
        fused_ok = valid_position(fused_lat, fused_lon)
        if not raw_pos_known:
            self.input_issues["no_raw_position"] += 1
        if raw_gps_stale:
            self.input_issues["stale_raw_gps"] += 1
        if not fused_ok:
            self.input_issues["no_fused_position"] += 1

        alt_rel = SchemaAdapter.extract_float(row, "alt_rel", default=0.0)
        airspeed = SchemaAdapter.extract_float(row, "airspeed", default=0.0)
        groundspeed = SchemaAdapter.extract_float(row, "groundspeed", default=0.0)
        flight_mode = SchemaAdapter.extract_str(row, "flight_mode", default="UNKNOWN")
        is_armed = SchemaAdapter.extract_bool_int(row, "is_armed", default=0)
        # D-02: unknown GPS health stays unknown (None); it is no longer assumed healthy.
        fix_opt = SchemaAdapter.extract_optional(row, "fix_type")
        sats_opt = SchemaAdapter.extract_optional(row, "satellites")
        eph_opt = SchemaAdapter.extract_optional(row, "eph")
        fix_type = int(fix_opt) if fix_opt is not None else None
        satellites = int(sats_opt) if (sats_opt is not None and int(sats_opt) != 255) else None
        eph = eph_opt if (eph_opt is not None and eph_opt < 655.0) else None
        gps_alt = SchemaAdapter.extract_float(row, "gps_alt", default=math.nan)
        baro_alt = SchemaAdapter.extract_float(row, "baro_alt", default=math.nan)
        roll_deg = SchemaAdapter.extract_float(row, "roll_deg", default=0.0)
        pitch_deg = SchemaAdapter.extract_float(row, "pitch_deg", default=0.0)
        vx = SchemaAdapter.extract_float(row, "vx", default=0.0)  # EKF north velocity (m/s)
        vy = SchemaAdapter.extract_float(row, "vy", default=0.0)  # EKF east velocity (m/s)

        ctx = {
            "flight_mode": flight_mode,
            "is_armed": is_armed,
            # Unknown fused position is reported as 0,0 ("no position" for mission impact).
            "lat": fused_lat if fused_ok else 0.0,
            "lon": fused_lon if fused_ok else 0.0,
            "alt_rel_m": alt_rel,
            "groundspeed_mps": groundspeed,
        }

        if self.start_time_s is None:
            self.start_time_s = t_current

        gps_time = SchemaAdapter.extract_optional(row, "raw_gps_time")

        if self.last_time_s is None:
            self.last_time_s = t_current
            if raw_ok:
                self._update_gps_ref(raw_lat, raw_lon, t_current, gps_time)
            self.last_alt_rel = alt_rel
            self.last_alt_time_s = t_current
            return emitted_alerts

        dt_frame = t_current - self.last_time_s
        if dt_frame < 0.0:
            # The time base stepped backwards (seen: NTP correcting a VM clock mid-flight).
            # Speeds across the step would be fake (a 290 m/s "jump"), so drop every
            # time-based reference and continue on the new time base.
            self.input_issues["time_backwards"] += 1
            self.last_time_s = t_current
            self._reset_kinematic_refs()
            return emitted_alerts
        self.last_time_s = t_current
        if dt_frame > float(guards.get("max_frame_gap_s", 3.0)):
            # No frames for a while (link loss, or a CSV whose no-fix rows were dropped).
            # Positions across the gap are not a jump or a drift: restart the references.
            self.input_issues["feed_gap"] += 1
            self._reset_kinematic_refs()
            if raw_ok:
                self._update_gps_ref(raw_lat, raw_lon, t_current, gps_time)
            self.last_alt_rel = alt_rel
            self.last_alt_time_s = t_current
            return emitted_alerts

        if dt_frame <= float(guards["min_gps_dt_s"]):
            return emitted_alerts

        # Start-up cold start (sensor/EKF boot), counted from the first frame
        if (t_current - self.start_time_s) < float(guards["cold_start_s"]):
            if raw_ok:
                self._update_gps_ref(raw_lat, raw_lon, t_current, gps_time)
            self.last_alt_rel = alt_rel
            self.last_alt_time_s = t_current
            return emitted_alerts

        is_armed_state = (is_armed == 1) if guards["require_armed"] else True
        is_airborne = is_armed_state and (alt_rel >= float(guards["min_airborne_alt_m"]))

        # V-2: take-off cold start. The ground station usually starts long before
        # take-off, so the start-up window above is over by then. The aerodynamic rules
        # therefore wait until the aircraft has been airborne for takeoff_settle_s, and
        # the wait restarts after every landing.
        if is_airborne:
            if self.airborne_since is None:
                self.airborne_since = t_current
        else:
            self.airborne_since = None
        settle_s = float(guards.get("takeoff_settle_s", guards["cold_start_s"]))
        in_flight = is_airborne and (t_current - self.airborne_since) >= settle_s

        # R1 implied velocity between two usable, distinct raw GPS samples. With the GPS
        # sample time the step is timed exactly; a repeated sample (same time) is ignored.
        v_implied = 0.0
        if raw_ok:
            if self.last_gps_pos is None:
                self._update_gps_ref(raw_lat, raw_lon, t_current, gps_time)
            else:
                if gps_time is not None and self.last_gps_sample_t is not None:
                    dt_gps = gps_time - self.last_gps_sample_t
                else:
                    dt_gps = t_current - self.last_gps_time_s
                dist_gps = haversine_distance_m(self.last_gps_pos[0], self.last_gps_pos[1], raw_lat, raw_lon)
                if dist_gps > float(guards["min_gps_displacement_m"]) and dt_gps > float(guards["min_gps_dt_s"]):
                    v_implied = dist_gps / dt_gps
                    self._update_gps_ref(raw_lat, raw_lon, t_current, gps_time)

        # =====================================================================
        # SENSOR INTEGRITY RULES (Armed state)
        # =====================================================================
        if is_armed_state:
            # RULE 3: GPS HEALTH
            # Degraded if any known indicator is bad, if raw GPS is stale (dropout,
            # D-04), if raw GPS has no usable position (D-01/D-03), or if both fix
            # and satellites are unknown (D-02). Unknown is never assumed healthy.
            reasons = []
            if fix_type is not None and fix_type < int(r3_cfg["min_fix_type"]):
                reasons.append(f"fix {fix_type}")
            if satellites is not None and satellites < int(r3_cfg["min_satellites"]):
                reasons.append(f"{satellites} satellites")
            if eph is not None and eph > float(r3_cfg["max_eph_m"]):
                reasons.append(f"EPH {eph:.2f}m")
            if raw_gps_stale and r3_cfg.get("stale_is_degraded", True):
                reasons.append(f"raw GPS stale {raw_gps_age:.1f}s")
            if not raw_pos_known and r3_cfg.get("no_position_is_degraded", True):
                reasons.append("no raw GPS position")
            health_unknown = fix_type is None and satellites is None
            if health_unknown:
                self.input_issues["gps_health_unknown"] += 1
                if r3_cfg.get("unknown_health_is_degraded", True):
                    reasons.append("fix and satellites unknown")
            is_gps_degraded = bool(reasons)
            r3 = self.rule_states["R3_GPS_HEALTH"]
            fix_s = "?" if fix_type is None else str(fix_type)
            sats_s = "?" if satellites is None else str(satellites)
            eph_s = "?" if eph is None else f"{eph:.2f}m"
            sats_obs = float(satellites) if satellites is not None else 0.0

            if is_gps_degraded:
                r3.violation_count += 1
                r3.normal_count = 0
                if r3.violation_count >= r3.persistence_required:
                    r3.is_active = True
                    is_crit = (fix_type is not None and fix_type <= int(r3_cfg["critical_min_fix"])) or \
                              (satellites is not None and satellites <= int(r3_cfg["critical_max_sats"])) or \
                              (raw_gps_stale and raw_gps_age >= float(r3_cfg.get("stale_critical_s", 5.0)))
                    severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                    alert = self.alert_mgr.process_violation(
                        rule_id="R3_GPS_HEALTH",
                        rule_name="GPS_Signal_Degradation",
                        severity=severity,
                        confidence=0.92,
                        description=(f"GPS health degraded: {', '.join(reasons)} "
                                     f"(Fix: {fix_s}, Sats: {sats_s}, EPH: {eph_s})."),
                        observed_value=sats_obs,
                        baseline_threshold=float(r3_cfg["min_satellites"]),
                        unit="satellites",
                        consecutive_violations=r3.violation_count,
                        flight_time_s=t_current,
                        flight_context=ctx,
                        mitigation_hint="Potential GPS jamming or RF degradation detected.",
                    )
                    if alert:
                        emitted_alerts.append(alert)
            else:
                r3.normal_count += 1
                if r3.normal_count >= r3.clearance_required and r3.is_active:
                    r3.is_active = False
                    r3.violation_count = 0
                    alert = self.alert_mgr.process_resolution(
                        rule_id="R3_GPS_HEALTH",
                        flight_time_s=t_current,
                        flight_context=ctx,
                        observed_value=sats_obs,
                        baseline_threshold=float(r3_cfg["min_satellites"]),
                        unit="satellites",
                    )
                    if alert:
                        emitted_alerts.append(alert)

            # RULE 5: GPS vs EKF POSITION DIVERGENCE
            # Skipped (no count either way) unless both positions are usable and the
            # raw fix is fresh: a stale or 0,0 raw position is a dropout, not spoofing.
            r5_cfg = self.cfg["R5_GPS_EKF_DIV"]
            r5 = self.rule_states["R5_GPS_EKF_DIV"]
            r5_usable = raw_ok and fused_ok
            gps_ekf_div_m = 0.0
            if r5_usable:
                # Move the raw fix forward by its age (feed field raw_gps_age_s) along the
                # EKF velocity: a fix that is 1.5 s old is ~35 m behind a 22 m/s aircraft,
                # which is lag (or a dropout starting), not spoofing.
                rn, re_ = 0.0, 0.0
                if raw_gps_age is not None and SchemaAdapter.has_field(row, "vx") and SchemaAdapter.has_field(row, "vy"):
                    rn, re_ = vx * raw_gps_age, vy * raw_gps_age
                dn, de = ne_offset_m(raw_lat, raw_lon, fused_lat, fused_lon)
                gps_ekf_div_m = math.hypot(dn - rn, de - re_)

            if not r5_usable:
                pass
            elif gps_ekf_div_m > float(r5_cfg["warning_m"]):
                r5.violation_count += 1
                r5.normal_count = 0
                if r5.violation_count >= r5.persistence_required:
                    r5.is_active = True
                    is_crit = gps_ekf_div_m >= float(r5_cfg["critical_m"])
                    severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                    alert = self.alert_mgr.process_violation(
                        rule_id="R5_GPS_EKF_DIV",
                        rule_name="GPS_EKF_Position_Divergence",
                        severity=severity,
                        confidence=0.95,
                        description=f"Raw GPS vs fused EKF divergence {gps_ekf_div_m:.2f}m exceeds threshold.",
                        observed_value=gps_ekf_div_m,
                        baseline_threshold=float(r5_cfg["warning_m"]),
                        unit="meters",
                        consecutive_violations=r5.violation_count,
                        flight_time_s=t_current,
                        flight_context=ctx,
                        mitigation_hint="GPS spoofing detected: raw coordinates deviate from inertial state.",
                    )
                    if alert:
                        emitted_alerts.append(alert)
            else:
                r5.normal_count += 1
                if r5.normal_count >= r5.clearance_required and r5.is_active:
                    r5.is_active = False
                    r5.violation_count = 0
                    alert = self.alert_mgr.process_resolution(
                        rule_id="R5_GPS_EKF_DIV",
                        flight_time_s=t_current,
                        flight_context=ctx,
                        observed_value=gps_ekf_div_m,
                        baseline_threshold=float(r5_cfg["warning_m"]),
                        unit="meters",
                    )
                    if alert:
                        emitted_alerts.append(alert)


            # RULE 4: VERTICAL ANOMALY
            r4_cfg, r4 = self.cfg["R4_VERTICAL"], self.rule_states["R4_VERTICAL"]
            alt_rate = 0.0
            rate_win = float(r4_cfg.get("rate_window_s", 0.0))
            if rate_win > 0.0:
                # Rate over ~rate_window_s: frame-to-frame differencing doubles turbulence noise.
                self.alt_hist.append((t_current, alt_rel))
                while len(self.alt_hist) > 2 and (t_current - self.alt_hist[1][0]) >= rate_win:
                    self.alt_hist.popleft()
                t0_alt, a0_alt = self.alt_hist[0]
                if t_current - t0_alt >= 0.5 * rate_win:
                    alt_rate = abs(alt_rel - a0_alt) / (t_current - t0_alt)
            elif self.last_alt_rel is not None and self.last_alt_time_s is not None:
                dt_alt = t_current - self.last_alt_time_s
                if dt_alt > float(guards["min_gps_dt_s"]):
                    alt_rate = abs(alt_rel - self.last_alt_rel) / dt_alt
            self.last_alt_rel, self.last_alt_time_s = alt_rel, t_current
            alt_disagree = abs(gps_alt - baro_alt) if (not math.isnan(gps_alt) and not math.isnan(baro_alt)) else 0.0
            rate_hit = alt_rate > float(r4_cfg["max_alt_rate_mps"])
            disagree_hit = alt_disagree > float(r4_cfg["max_alt_disagreement_m"])
            if rate_hit or disagree_hit:
                r4.violation_count += 1; r4.normal_count = 0
                if r4.violation_count >= r4.persistence_required:
                    r4.is_active = True
                    sev = AlertSeverity.CRITICAL if disagree_hit else AlertSeverity.WARNING
                    obs = alt_disagree if disagree_hit else alt_rate
                    thr = float(r4_cfg["max_alt_disagreement_m"]) if disagree_hit else float(r4_cfg["max_alt_rate_mps"])
                    unit = "meters" if disagree_hit else "m/s"
                    desc = f"GPS/baro alt disagreement {alt_disagree:.2f}m > {thr:.1f}m." if disagree_hit else f"Vertical rate {alt_rate:.2f} m/s > {thr:.1f} m/s."
                    alert = self.alert_mgr.process_violation("R4_VERTICAL", "Vertical_Navigation_Anomaly", sev, 0.90, desc, obs, thr, unit, r4.violation_count, t_current, ctx, "Verify barometric and GPS altitude sources.")
                    if alert: emitted_alerts.append(alert)
            else:
                r4.normal_count += 1
                if r4.normal_count >= r4.clearance_required and r4.is_active:
                    r4.is_active = False; r4.violation_count = 0
                    alert = self.alert_mgr.process_resolution("R4_VERTICAL", t_current, ctx, alt_disagree, float(r4_cfg["max_alt_disagreement_m"]), "meters")
                    if alert: emitted_alerts.append(alert)

        # =====================================================================
        # AERODYNAMIC RULES (Airborne state: armed AND alt_rel >= 5m)
        # =====================================================================
        if not in_flight:
            # On the ground, climbing out (V-2) or just landed: reset the flight-phase
            # state and close any flight-phase alert that is still open.
            self.drift_window.clear()
            self.r6_gap_n = 0.0
            self.r6_gap_e = 0.0
            self.r6_prev_raw = None
            self.r6_prev_t = None
            self.wind_est = None
            for rid in self.AERO_RULES:
                st = self.rule_states[rid]
                st.violation_count = 0
                st.normal_count = 0
                if st.is_active:
                    st.is_active = False
                    alert = self.alert_mgr.process_resolution(rid, t_current, ctx, 0.0, 0.0, "n/a")
                    if alert:
                        emitted_alerts.append(alert)
            return emitted_alerts

        vel_present = SchemaAdapter.has_field(row, "vx") and SchemaAdapter.has_field(row, "vy")

        # RULE 1: KINEMATIC ANOMALY (Step Jumps)
        # Scored as the implied speed ABOVE groundspeed: a dropped GPS sample doubles the
        # implied speed (2 x 25 m/s) without being a jump; a spoofed step is far larger.
        r1_cfg = self.cfg["R1_KINEMATIC"]
        r1 = self.rule_states["R1_KINEMATIC"]
        if r1_cfg.get("relative_to_groundspeed", True):
            r1_speed = max(0.0, v_implied - groundspeed)
        else:
            r1_speed = v_implied
        is_crit = r1_speed >= float(r1_cfg["critical_mps"])
        is_warn = r1_speed >= float(r1_cfg["warning_mps"])

        if not raw_ok:
            pass  # no usable raw fix this frame: neither a violation nor a clearance
        elif is_warn:
            r1.violation_count += 1
            r1.normal_count = 0
            if is_crit or r1.violation_count >= r1.persistence_required:
                r1.is_active = True
                severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                conf = min(1.0, 0.75 + (v_implied / 100.0) * 0.25)
                alert = self.alert_mgr.process_violation(
                    rule_id="R1_KINEMATIC",
                    rule_name="GPS_Kinematic_Implied_Velocity",
                    severity=severity,
                    confidence=conf,
                    description=(f"Implied GPS velocity {v_implied:.1f} m/s is {r1_speed:.1f} m/s above "
                                 f"groundspeed ({groundspeed:.1f} m/s)."),
                    observed_value=r1_speed,
                    baseline_threshold=float(r1_cfg["critical_mps"] if is_crit else r1_cfg["warning_mps"]),
                    unit="m/s",
                    consecutive_violations=r1.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Kinematic jump detected. Suspected GPS spoofing.",
                )
                if alert:
                    emitted_alerts.append(alert)
        else:
            r1.normal_count += 1
            if r1.normal_count >= r1.clearance_required and r1.is_active:
                r1.is_active = False
                r1.violation_count = 0
                alert = self.alert_mgr.process_resolution(
                    rule_id="R1_KINEMATIC",
                    flight_time_s=t_current,
                    flight_context=ctx,
                    observed_value=r1_speed,
                    baseline_threshold=float(r1_cfg["warning_mps"]),
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # RULE 2: AIRSPEED vs GROUND VELOCITY (V-1: wind-compensated)
        # |airspeed - groundspeed| IS the wind, so a steady wind used to trip R2. With
        # heading and EKF velocity the wind vector is estimated (ground velocity minus
        # air velocity, smoothed over wind_tau_s) and only a sudden departure from it
        # counts. Without those inputs the old scalar comparison is used.
        r2_cfg = self.cfg["R2_SPEED_DELTA"]
        r2 = self.rule_states["R2_SPEED_DELTA"]
        yaw_deg = SchemaAdapter.extract_optional(row, "yaw_deg")
        r2_vector = vel_present and yaw_deg is not None and SchemaAdapter.has_field(row, "airspeed")
        if r2_vector:
            yaw = math.radians(yaw_deg)
            wind_n = vx - airspeed * math.cos(yaw)
            wind_e = vy - airspeed * math.sin(yaw)
            if self.wind_est is None:
                self.wind_est = (wind_n, wind_e)
            speed_delta = math.hypot(wind_n - self.wind_est[0], wind_e - self.wind_est[1])
            alpha = min(1.0, dt_frame / float(r2_cfg.get("wind_tau_s", 20.0)))
            self.wind_est = (self.wind_est[0] + alpha * (wind_n - self.wind_est[0]),
                             self.wind_est[1] + alpha * (wind_e - self.wind_est[1]))
            r2_warn = float(r2_cfg.get("wind_comp_warning_mps", r2_cfg["warning_mps"]))
            r2_crit = float(r2_cfg.get("wind_comp_critical_mps", r2_cfg["critical_mps"]))
            wind_spd = math.hypot(*self.wind_est)
            r2_desc = (f"Air/ground velocity mismatch {speed_delta:.2f} m/s beyond the estimated "
                       f"{wind_spd:.1f} m/s wind.")
        else:
            speed_delta = abs(airspeed - groundspeed)
            r2_warn, r2_crit = float(r2_cfg["warning_mps"]), float(r2_cfg["critical_mps"])
            r2_desc = f"Airspeed-Groundspeed delta is {speed_delta:.2f} m/s (no heading/velocity: wind not removed)."

        if speed_delta > r2_warn:
            r2.violation_count += 1
            r2.normal_count = 0
            if r2.violation_count >= r2.persistence_required:
                r2.is_active = True
                severity = AlertSeverity.CRITICAL if speed_delta >= r2_crit else AlertSeverity.WARNING
                alert = self.alert_mgr.process_violation(
                    rule_id="R2_SPEED_DELTA",
                    rule_name="Airspeed_Groundspeed_Discrepancy",
                    severity=severity,
                    confidence=0.85,
                    description=r2_desc,
                    observed_value=speed_delta,
                    baseline_threshold=r2_warn,
                    unit="m/s",
                    consecutive_violations=r2.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Check Pitot tube / airspeed sensor, or GPS velocity integrity.",
                )
                if alert:
                    emitted_alerts.append(alert)
        else:
            r2.normal_count += 1
            if r2.normal_count >= r2.clearance_required and r2.is_active:
                r2.is_active = False
                r2.violation_count = 0
                alert = self.alert_mgr.process_resolution(
                    rule_id="R2_SPEED_DELTA",
                    flight_time_s=t_current,
                    flight_context=ctx,
                    observed_value=speed_delta,
                    baseline_threshold=r2_warn,
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # =====================================================================
        # RULE 6: SLOW GPS DRIFT + HELD-OFFSET LATCH
        #   (a) rate signal  : over a short window, GPS displacement vs the displacement
        #                      dead-reckoned from EKF velocity (vector, so turns do not
        #                      matter). Without vx/vy: chord speed vs mean groundspeed.
        #   (b) offset signal: cumulative GPS displacement minus the integral of the
        #                      EKF velocity. This equals the standing spoof offset, so a
        #                      *held* offset stays visible after the drift rate settles.
        #   The alert stays ACTIVE while either signal fires and only RESOLVES once the
        #   drift rate is normal AND the held offset has collapsed.
        # =====================================================================
        r6_cfg = self.cfg["R6_DRIFT"]
        r6 = self.rule_states["R6_DRIFT"]

        # (b) GPS-vs-dead-reckoning gap; stands down without vx/vy (no 0-velocity default).
        if not raw_ok:
            # GPS dropout / no fix: stop integrating across the hole and drop the rate
            # window; the held gap is kept and R6 neither fires nor clears this frame.
            self.r6_prev_raw = None
            self.r6_prev_t = None
            self.drift_window.clear()
        elif vel_present:
            if self.r6_prev_raw is not None and self.r6_prev_t is not None:
                dt_gap = t_current - self.r6_prev_t
                if dt_gap > float(guards["min_gps_dt_s"]):
                    dn_gps, de_gps = ne_offset_m(self.r6_prev_raw[0], self.r6_prev_raw[1], raw_lat, raw_lon)
                    self.r6_gap_n += dn_gps - vx * dt_gap
                    self.r6_gap_e += de_gps - vy * dt_gap
            self.r6_prev_raw = (raw_lat, raw_lon)
            self.r6_prev_t = t_current
        else:
            self.r6_gap_n = 0.0
            self.r6_gap_e = 0.0
            self.r6_prev_raw = None
            self.r6_prev_t = None
        gap_m = math.hypot(self.r6_gap_n, self.r6_gap_e)

        # (a) short-window drift-rate signal
        if raw_ok:
            self.drift_window.append((t_current, raw_lat, raw_lon, groundspeed,
                                      vx if vel_present else None, vy if vel_present else None))
        while self.drift_window and (t_current - self.drift_window[0][0]) > self.drift_window_s:
            self.drift_window.popleft()

        speed_trend_delta = 0.0
        v_gps_win = 0.0
        avg_groundspeed = 0.0
        rate_ready = False
        if raw_ok and len(self.drift_window) >= int(r6_cfg["min_window_samples"]):
            w = self.drift_window
            t_win_start, lat_start, lon_start = w[0][0], w[0][1], w[0][2]
            dt_win = t_current - t_win_start
            if dt_win >= float(r6_cfg["min_window_dt_s"]):
                rate_ready = True
                dist_win = haversine_distance_m(lat_start, lon_start, raw_lat, raw_lon)
                v_gps_win = dist_win / dt_win
                avg_groundspeed = sum(f[3] for f in w) / len(w)
                if all(f[4] is not None for f in w):
                    # dead-reckoned displacement over the window (trapezoid on vx, vy)
                    dr_n = sum((w[i][0] - w[i - 1][0]) * (w[i][4] + w[i - 1][4]) / 2.0 for i in range(1, len(w)))
                    dr_e = sum((w[i][0] - w[i - 1][0]) * (w[i][5] + w[i - 1][5]) / 2.0 for i in range(1, len(w)))
                    gps_n, gps_e = ne_offset_m(lat_start, lon_start, raw_lat, raw_lon)
                    # The raw fix trails the EKF by the GPS latency, so in a turn the GPS
                    # displacement is the dead-reckoned one minus lag * (velocity change).
                    lag = float(r6_cfg.get("gps_lag_s", 0.0))
                    dr_n -= lag * (w[-1][4] - w[0][4])
                    dr_e -= lag * (w[-1][5] - w[0][5])
                    speed_trend_delta = math.hypot(gps_n - dr_n, gps_e - dr_e) / dt_win
                else:
                    speed_trend_delta = abs(v_gps_win - avg_groundspeed)

        hold_warn_m = float(r6_cfg["hold_warning_m"])
        hold_crit_m = float(r6_cfg["hold_critical_m"])
        hold_clear_m = float(r6_cfg["hold_clear_m"])

        rate_hit = rate_ready and (speed_trend_delta > float(r6_cfg["warning_mps"]))
        hold_hit = gap_m > hold_warn_m

        if not raw_ok:
            pass
        elif rate_hit or hold_hit:
            r6.violation_count += 1
            r6.normal_count = 0
            if r6.violation_count >= r6.persistence_required:
                r6.is_active = True
                rate_crit = rate_ready and speed_trend_delta >= float(r6_cfg["critical_mps"])
                hold_crit = gap_m >= hold_crit_m
                severity = AlertSeverity.CRITICAL if (rate_crit or hold_crit) else AlertSeverity.WARNING
                if hold_hit:
                    observed_value = gap_m
                    baseline_threshold = hold_warn_m
                    unit = "meters"
                    description = (f"Sustained GPS position offset {gap_m:.1f}m vs inertial "
                                   f"dead-reckoning (drift rate {speed_trend_delta:.2f} m/s).")
                    mitigation = "Held GPS spoof: position diverges from EKF velocity integral."
                else:
                    observed_value = speed_trend_delta
                    baseline_threshold = float(r6_cfg["warning_mps"])
                    unit = "m/s"
                    description = (f"GPS motion departs from inertial dead-reckoning by {speed_trend_delta:.2f} m/s "
                                   f"over {self.drift_window_s:.0f}s (GPS {v_gps_win:.1f} m/s, groundspeed {avg_groundspeed:.1f} m/s).")
                    mitigation = "Slow GPS drift detected: displacement does not match the aircraft's velocity."
                alert = self.alert_mgr.process_violation(
                    rule_id="R6_DRIFT",
                    rule_name="GPS_Velocity_Trend_Discrepancy",
                    severity=severity,
                    confidence=0.90,
                    description=description,
                    observed_value=observed_value,
                    baseline_threshold=baseline_threshold,
                    unit=unit,
                    consecutive_violations=r6.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint=mitigation,
                )
                if alert:
                    emitted_alerts.append(alert)
        else:
            r6.normal_count += 1
            # Latch: resolve only when the rate has settled AND the held offset collapsed.
            if (r6.is_active and r6.normal_count >= r6.clearance_required
                    and gap_m <= hold_clear_m):
                r6.is_active = False
                r6.violation_count = 0
                alert = self.alert_mgr.process_resolution(
                    rule_id="R6_DRIFT",
                    flight_time_s=t_current,
                    flight_context=ctx,
                    observed_value=gap_m,
                    baseline_threshold=hold_warn_m,
                    unit="meters",
                )
                if alert:
                    emitted_alerts.append(alert)

        # RULE 7: ATTITUDE LIMIT BREACH (SC-03). Stands down when the feed has no attitude
        # (a 0 default would read as "level" and hide nothing, but also prove nothing).
        r7_cfg, r7 = self.cfg["R7_ATTITUDE"], self.rule_states["R7_ATTITUDE"]
        if SchemaAdapter.has_field(row, "roll_deg") or SchemaAdapter.has_field(row, "pitch_deg"):
            ar, ap = abs(roll_deg), abs(pitch_deg)
            rw, rc = float(r7_cfg["roll_warning_deg"]), float(r7_cfg["roll_critical_deg"])
            pw, pc = float(r7_cfg["pitch_warning_deg"]), float(r7_cfg["pitch_critical_deg"])
            if (ar > rw) or (ap > pw):
                r7.violation_count += 1; r7.normal_count = 0
                if r7.violation_count >= r7.persistence_required:
                    r7.is_active = True
                    sev = AlertSeverity.CRITICAL if ((ar > rc) or (ap > pc)) else AlertSeverity.WARNING
                    use_r = ar > rw
                    obs, thr, ax = (ar, rw, "roll") if use_r else (ap, pw, "pitch")
                    alert = self.alert_mgr.process_violation("R7_ATTITUDE", "Attitude_Limit_Breach", sev, 0.92, f"Reported {ax} {obs:.1f} deg > {thr:.1f} deg.", obs, thr, "deg", r7.violation_count, t_current, ctx, "Review IMU/AHRS integrity.")
                    if alert: emitted_alerts.append(alert)
            else:
                r7.normal_count += 1
                if r7.normal_count >= r7.clearance_required and r7.is_active:
                    r7.is_active = False; r7.violation_count = 0
                    alert = self.alert_mgr.process_resolution("R7_ATTITUDE", t_current, ctx, ar, rw, "deg")
                    if alert: emitted_alerts.append(alert)

        return emitted_alerts
