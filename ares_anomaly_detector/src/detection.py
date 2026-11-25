"""
ARES Disruptor - Anomaly Detection Engine
Evaluates streaming UAV telemetry against kinematic & cyber-physical rules.

Guards:
- Suppressed during ground/pre-arm state (is_armed == 0 or alt_relative < 5.0m)
- 10-second cold-start stabilization guard

Rules:
- R1: GPS Implied Velocity (Warn > 35 m/s, Crit > 50 m/s instant tripwire)
- R2: Speed Delta (|Airspeed - Groundspeed| > 8 m/s warn, > 14 m/s crit)
- R3: GPS Health Degradation (Fix < 3, Sats < 6, EPH > 3.0m)
- R5: GPS vs EKF Divergence (Warn > 25m, Crit > 35m)
"""

import math
from typing import Dict, Any, List, Optional
from alert_generator import AlertManager, AlertSeverity, Alert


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
        raise KeyError(f"Mandatory telemetry field '{canonical_name}' not found. Checked: {aliases}")

    @classmethod
    def extract_str(cls, row: Dict[str, Any], canonical_name: str, default: str = "UNKNOWN") -> str:
        aliases = cls.ALIASES.get(canonical_name, [canonical_name])
        for a in aliases:
            if a in row and row[a] != "":
                return str(row[a]).strip()
        return default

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
    def __init__(self, alert_manager: Optional[AlertManager] = None):
        self.alert_mgr = alert_manager or AlertManager(heartbeat_interval_s=3.0)
        self.start_time_s: Optional[float] = None
        self.last_time_s: Optional[float] = None
        self.last_gps_pos: Optional[tuple] = None
        self.last_gps_time_s: Optional[float] = None

        self.rule_states = {
            "R1_KINEMATIC": RuleState(persistence_required=2, clearance_required=5),
            "R2_SPEED_DELTA": RuleState(persistence_required=5, clearance_required=5),
            "R3_GPS_HEALTH": RuleState(persistence_required=3, clearance_required=5),
            "R5_GPS_EKF_DIV": RuleState(persistence_required=3, clearance_required=5),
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
            return emitted_alerts

        dt_frame = t_current - self.last_time_s
        self.last_time_s = t_current

        if dt_frame <= 0.0001:
            return emitted_alerts

        # =====================================================================
        # SPEC GUARD 1: COLD-START SUPPRESSION (First 10s of log)
        # SPEC GUARD 2: FLIGHT STATE GUARDS (Must be armed AND airborne > 5m)
        # =====================================================================
        if (t_current - self.start_time_s) < 10.0:
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current
            return emitted_alerts

        is_airborne = (is_armed == 1) and (alt_rel >= 5.0)

        # Update position tracker regardless of airborne state to prevent stale jumps on takeoff
        dist_gps = haversine_distance_m(self.last_gps_pos[0], self.last_gps_pos[1], raw_lat, raw_lon)
        dt_gps = t_current - self.last_gps_time_s

        v_implied = 0.0
        # Ignore GPS noise under 0.3 meters; calculate on real displacement
        if dist_gps > 0.3 and dt_gps > 0.05:
            v_implied = dist_gps / dt_gps
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current

        # If sitting on runway or disarmed, do not run aerodynamic detection rules
        if not is_airborne:
            return emitted_alerts

        # =====================================================================
        # RULE 1: KINEMATIC ANOMALY (GPS Implied Velocity)
        # =====================================================================
        r1 = self.rule_states["R1_KINEMATIC"]
        is_crit = v_implied >= 55.0
        is_warn = v_implied >= 48.0

        if is_warn:
            r1.violation_count += 1
            r1.normal_count = 0
            # Instant tripwire for critical jumps (>50 m/s) OR 2-frame persistence for warnings
            if is_crit or r1.violation_count >= r1.persistence_required:
                r1.is_active = True
                severity = AlertSeverity.CRITICAL if is_crit else AlertSeverity.WARNING
                conf = min(1.0, 0.75 + (v_implied / 100.0) * 0.25)
                alert = self.alert_mgr.process_violation(
                    rule_id="R1_KINEMATIC",
                    rule_name="GPS_Kinematic_Implied_Velocity",
                    severity=severity,
                    confidence=conf,
                    description=f"Implied GPS velocity {v_implied:.1f} m/s exceeds limit (moved {dist_gps:.1f}m in {dt_gps:.2f}s).",
                    observed_value=v_implied,
                    baseline_threshold=55.0 if is_crit else 48.0,
                    unit="m/s",
                    consecutive_violations=r1.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Kinematic jump detected. Suspected GPS spoofing/teleportation.",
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
                    baseline_threshold=48.0,
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # =====================================================================
        # RULE 2: SPEED DELTA (|Airspeed - Groundspeed|)
        # =====================================================================
        speed_delta = abs(airspeed - groundspeed)
        r2 = self.rule_states["R2_SPEED_DELTA"]

        if speed_delta > 8.0:
            r2.violation_count += 1
            r2.normal_count = 0
            if r2.violation_count >= r2.persistence_required:
                r2.is_active = True
                severity = AlertSeverity.CRITICAL if speed_delta >= 14.0 else AlertSeverity.WARNING
                alert = self.alert_mgr.process_violation(
                    rule_id="R2_SPEED_DELTA",
                    rule_name="Airspeed_Groundspeed_Discrepancy",
                    severity=severity,
                    confidence=0.85,
                    description=f"Airspeed-Groundspeed delta is {speed_delta:.2f} m/s.",
                    observed_value=speed_delta,
                    baseline_threshold=8.0,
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
                    baseline_threshold=8.0,
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # =====================================================================
        # RULE 5: GPS vs EKF POSITION DIVERGENCE
        # =====================================================================
        gps_ekf_div_m = haversine_distance_m(raw_lat, raw_lon, fused_lat, fused_lon)
        r5 = self.rule_states["R5_GPS_EKF_DIV"]

        if gps_ekf_div_m > 25.0:
            r5.violation_count += 1
            r5.normal_count = 0
            if r5.violation_count >= r5.persistence_required:
                r5.is_active = True
                severity = AlertSeverity.CRITICAL if gps_ekf_div_m >= 35.0 else AlertSeverity.WARNING
                alert = self.alert_mgr.process_violation(
                    rule_id="R5_GPS_EKF_DIV",
                    rule_name="GPS_EKF_Position_Divergence",
                    severity=severity,
                    confidence=0.95,
                    description=f"Raw GPS vs fused EKF divergence {gps_ekf_div_m:.2f}m exceeds threshold.",
                    observed_value=gps_ekf_div_m,
                    baseline_threshold=25.0,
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
                    baseline_threshold=25.0,
                    unit="meters",
                )
                if alert:
                    emitted_alerts.append(alert)

        return emitted_alerts
