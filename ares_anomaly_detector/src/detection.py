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
    }

    @classmethod
    def extract_float(cls, row: Dict[str, Any], canonical_name: str, default: Optional[float] = None) -> float:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if a in row and row[a] != "":
                try:
                    return float(row[a])
                except (ValueError, TypeError):
                    pass
        if default is not None:
            return default
        raise KeyError(f"Mandatory field '{canonical_name}' not found. Checked: {aliases}")

    @classmethod
    def extract_str(cls, row: Dict[str, Any], canonical_name: str, default: str = "UNKNOWN") -> str:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if a in row and row[a] != "":
                return str(row[a]).strip()
        return default

    @classmethod
    def has_field(cls, row: Dict[str, Any], canonical_name: str) -> bool:
        """True if any alias for this canonical field is present and non-empty.
        Used so rules (e.g. R6 held-offset) can stand down when the live feed
        does not yet carry a required channel, instead of reading a 0 default."""
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        return any(a in row and row[a] != "" for a in aliases)

    @classmethod
    def extract_bool_int(cls, row: Dict[str, Any], canonical_name: str, default: int = 0) -> int:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if a in row and row[a] != "":
                v = str(row[a]).strip().lower()
                return 1 if v in ("1", "true", "yes") else 0
        return default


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

    def process_frame(self, row: Dict[str, Any]) -> List[Alert]:
        emitted_alerts: List[Alert] = []

        t_current = SchemaAdapter.extract_float(row, "time")
        raw_lat = SchemaAdapter.extract_float(row, "raw_lat")
        raw_lon = SchemaAdapter.extract_float(row, "raw_lon")
        fused_lat = SchemaAdapter.extract_float(row, "fused_lat")
        fused_lon = SchemaAdapter.extract_float(row, "fused_lon")
        alt_rel = SchemaAdapter.extract_float(row, "alt_rel", default=0.0)
        airspeed = SchemaAdapter.extract_float(row, "airspeed", default=0.0)
        groundspeed = SchemaAdapter.extract_float(row, "groundspeed", default=0.0)
        flight_mode = SchemaAdapter.extract_str(row, "flight_mode", default="UNKNOWN")
        is_armed = SchemaAdapter.extract_bool_int(row, "is_armed", default=0)
        fix_type = int(SchemaAdapter.extract_float(row, "fix_type", default=3))
        satellites = int(SchemaAdapter.extract_float(row, "satellites", default=10))
        eph = SchemaAdapter.extract_float(row, "eph", default=1.0)
        gps_alt = SchemaAdapter.extract_float(row, "gps_alt", default=math.nan)
        baro_alt = SchemaAdapter.extract_float(row, "baro_alt", default=math.nan)
        roll_deg = SchemaAdapter.extract_float(row, "roll_deg", default=0.0)
        pitch_deg = SchemaAdapter.extract_float(row, "pitch_deg", default=0.0)
        vx = SchemaAdapter.extract_float(row, "vx", default=0.0)  # EKF north velocity (m/s)
        vy = SchemaAdapter.extract_float(row, "vy", default=0.0)  # EKF east velocity (m/s)

        ctx = {
            "flight_mode": flight_mode,
            "is_armed": is_armed,
            "lat": fused_lat,
            "lon": fused_lon,
            "alt_rel_m": alt_rel,
            "groundspeed_mps": groundspeed,
        }

        if self.start_time_s is None:
            self.start_time_s = t_current

        if self.last_time_s is None:
            self.last_time_s = t_current
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current
            self.last_alt_rel = alt_rel
            self.last_alt_time_s = t_current
            return emitted_alerts

        dt_frame = t_current - self.last_time_s
        self.last_time_s = t_current

        guards = self.cfg["guards"]
        if dt_frame <= float(guards["min_gps_dt_s"]):
            return emitted_alerts

        # Cold start guard
        if (t_current - self.start_time_s) < float(guards["cold_start_s"]):
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current
            self.last_alt_rel = alt_rel
            self.last_alt_time_s = t_current
            return emitted_alerts

        is_armed_state = (is_armed == 1) if guards["require_armed"] else True
        is_airborne = is_armed_state and (alt_rel >= float(guards["min_airborne_alt_m"]))

        dist_gps = haversine_distance_m(self.last_gps_pos[0], self.last_gps_pos[1], raw_lat, raw_lon)
        dt_gps = t_current - self.last_gps_time_s

        v_implied = 0.0
        if dist_gps > float(guards["min_gps_displacement_m"]) and dt_gps > float(guards["min_gps_dt_s"]):
            v_implied = dist_gps / dt_gps
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current

        # =====================================================================
        # SENSOR INTEGRITY RULES (Armed state)
        # =====================================================================
        if is_armed_state:
            # RULE 3: GPS HEALTH
            r3_cfg = self.cfg["R3_GPS_HEALTH"]
            is_gps_degraded = (fix_type < int(r3_cfg["min_fix_type"])) or \
                              (satellites != 255 and satellites < int(r3_cfg["min_satellites"])) or \
                              (eph < 655.0 and eph > float(r3_cfg["max_eph_m"]))
            r3 = self.rule_states["R3_GPS_HEALTH"]

            if is_gps_degraded:
                r3.violation_count += 1
                r3.normal_count = 0
                if r3.violation_count >= r3.persistence_required:
                    r3.is_active = True
                    is_crit = (fix_type <= int(r3_cfg["critical_min_fix"])) or (satellites != 255 and satellites <= int(r3_cfg["critical_max_sats"]))
                    severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                    alert = self.alert_mgr.process_violation(
                        rule_id="R3_GPS_HEALTH",
                        rule_name="GPS_Signal_Degradation",
                        severity=severity,
                        confidence=0.92,
                        description=f"GPS health degraded (Fix: {fix_type}, Sats: {satellites}, EPH: {eph:.2f}m).",
                        observed_value=float(satellites),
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
                        observed_value=float(satellites),
                        baseline_threshold=float(r3_cfg["min_satellites"]),
                        unit="satellites",
                    )
                    if alert:
                        emitted_alerts.append(alert)

            # RULE 5: GPS vs EKF POSITION DIVERGENCE
            r5_cfg = self.cfg["R5_GPS_EKF_DIV"]
            gps_ekf_div_m = haversine_distance_m(raw_lat, raw_lon, fused_lat, fused_lon)
            r5 = self.rule_states["R5_GPS_EKF_DIV"]

            if gps_ekf_div_m > float(r5_cfg["warning_m"]):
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
            if self.last_alt_rel is not None and self.last_alt_time_s is not None:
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
        if not is_airborne:
            self.drift_window.clear()
            # Reset the held-offset accumulator so pre-flight taxiing / disarmed
            # segments never seed a spurious gap into the airborne window.
            self.r6_gap_n = 0.0
            self.r6_gap_e = 0.0
            self.r6_prev_raw = None
            self.r6_prev_t = None
            return emitted_alerts

        # RULE 1: KINEMATIC ANOMALY (Step Jumps)
        r1_cfg = self.cfg["R1_KINEMATIC"]
        r1 = self.rule_states["R1_KINEMATIC"]
        is_crit = v_implied >= float(r1_cfg["critical_mps"])
        is_warn = v_implied >= float(r1_cfg["warning_mps"])

        if is_warn:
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
                    description=f"Implied GPS velocity {v_implied:.1f} m/s exceeds threshold.",
                    observed_value=v_implied,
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
                    observed_value=v_implied,
                    baseline_threshold=float(r1_cfg["warning_mps"]),
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # RULE 2: SPEED DELTA (|Airspeed - Groundspeed|)
        r2_cfg = self.cfg["R2_SPEED_DELTA"]
        speed_delta = abs(airspeed - groundspeed)
        r2 = self.rule_states["R2_SPEED_DELTA"]

        if speed_delta > float(r2_cfg["warning_mps"]):
            r2.violation_count += 1
            r2.normal_count = 0
            if r2.violation_count >= r2.persistence_required:
                r2.is_active = True
                is_crit = speed_delta >= float(r2_cfg["critical_mps"])
                severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                alert = self.alert_mgr.process_violation(
                    rule_id="R2_SPEED_DELTA",
                    rule_name="Airspeed_Groundspeed_Discrepancy",
                    severity=severity,
                    confidence=0.85,
                    description=f"Airspeed-Groundspeed delta is {speed_delta:.2f} m/s.",
                    observed_value=speed_delta,
                    baseline_threshold=float(r2_cfg["warning_mps"]),
                    unit="m/s",
                    consecutive_violations=r2.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Check Pitot tube or wind sensor.",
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
                    baseline_threshold=float(r2_cfg["warning_mps"]),
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # =====================================================================
        # RULE 6: SLOW GPS DRIFT + HELD-OFFSET LATCH
        #   (a) rate signal  : short-window GPS displacement speed vs groundspeed
        #                      (catches the drift ramp quickly).
        #   (b) offset signal: cumulative GPS displacement minus the integral of
        #                      the EKF velocity (vx north, vy east). This gap
        #                      equals the standing spoof offset, so a *held*
        #                      offset stays visible after the drift rate settles.
        #                      Vector form -> turning does not matter.
        #   The alert stays ACTIVE while either signal fires and only RESOLVES
        #   once the drift rate is normal AND the held offset has collapsed.
        # =====================================================================
        r6_cfg = self.cfg["R6_DRIFT"]
        r6 = self.rule_states["R6_DRIFT"]

        # (b) accumulate the GPS-vs-dead-reckoning position gap. Requires the EKF
        # velocity channel (vx, vy). If the feed does not carry it, stand the
        # held-offset latch down (gap stays 0) so a 0-velocity default cannot make
        # ordinary GPS motion look like a spoof -- the rate signal still runs.
        vel_present = SchemaAdapter.has_field(row, "vx") and SchemaAdapter.has_field(row, "vy")
        if vel_present:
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
        self.drift_window.append((t_current, raw_lat, raw_lon, groundspeed))
        while self.drift_window and (t_current - self.drift_window[0][0]) > self.drift_window_s:
            self.drift_window.popleft()

        speed_trend_delta = 0.0
        v_gps_win = 0.0
        avg_groundspeed = 0.0
        rate_ready = False
        if len(self.drift_window) >= int(r6_cfg["min_window_samples"]):
            t_win_start, lat_start, lon_start, _ = self.drift_window[0]
            dt_win = t_current - t_win_start
            if dt_win >= float(r6_cfg["min_window_dt_s"]):
                rate_ready = True
                dist_win = haversine_distance_m(lat_start, lon_start, raw_lat, raw_lon)
                v_gps_win = dist_win / dt_win
                avg_groundspeed = sum(f[3] for f in self.drift_window) / len(self.drift_window)
                speed_trend_delta = abs(v_gps_win - avg_groundspeed)

        hold_warn_m = float(r6_cfg["hold_warning_m"])
        hold_crit_m = float(r6_cfg["hold_critical_m"])
        hold_clear_m = float(r6_cfg["hold_clear_m"])

        rate_hit = rate_ready and (speed_trend_delta > float(r6_cfg["warning_mps"]))
        hold_hit = gap_m > hold_warn_m

        if rate_hit or hold_hit:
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
                    description = (f"GPS windowed velocity ({v_gps_win:.1f} m/s) differs from "
                                   f"groundspeed ({avg_groundspeed:.1f} m/s) by {speed_trend_delta:.2f} m/s.")
                    mitigation = "Slow GPS drift detected: displacement does not match groundspeed."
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


        # RULE 7: ATTITUDE LIMIT BREACH (SC-03; preserves R6_DRIFT)
        r7_cfg, r7 = self.cfg["R7_ATTITUDE"], self.rule_states["R7_ATTITUDE"]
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
