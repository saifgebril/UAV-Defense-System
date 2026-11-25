"""
ARES Disruptor - Anomaly Detection Engine
Evaluates streaming UAV telemetry against kinematic & cyber-physical rules.

Guards:
- 10-second cold-start stabilization guard
- Aerodynamic rules (R1, R2, R6) require armed AND airborne (alt_relative >= 5.0m)
- Sensor health rules (R3, R5) require armed state (is_armed == 1, even below 5m)

Rules:
- R1: GPS Implied Velocity (Kinematic step jump: Warn > 48 m/s, Crit > 55 m/s)
- R2: Speed Delta (|Airspeed - Groundspeed| > 8 m/s warn, > 14 m/s crit)
- R3: GPS Health Degradation (Fix < 3, Sats < 6, EPH > 3.0m)
- R5: GPS vs EKF Divergence (Warn > 25m, Crit > 35m)
- R6: GPS Track/Speed Kinematic Drift (|V_gps_window - V_groundspeed| > 4.5 m/s)
"""

import math
from collections import deque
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
        "heading": ["heading", "yaw_deg", "hdg", "yaw"],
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
        raise KeyError(f"Mandatory field '{canonical_name}' not found. Checked: {aliases}")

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

        self.drift_window = deque()
        self.drift_window_s = 5.0

        self.rule_states = {
            "R1_KINEMATIC": RuleState(persistence_required=2, clearance_required=5),
            "R2_SPEED_DELTA": RuleState(persistence_required=5, clearance_required=5),
            "R3_GPS_HEALTH": RuleState(persistence_required=3, clearance_required=5),
            "R5_GPS_EKF_DIV": RuleState(persistence_required=3, clearance_required=5),
            "R6_DRIFT": RuleState(persistence_required=6, clearance_required=5),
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

        # Cold start guard: 10s
        if (t_current - self.start_time_s) < 10.0:
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current
            return emitted_alerts

        # Armed & Airborne state checks
        is_armed_state = (is_armed == 1)
        is_airborne = is_armed_state and (alt_rel >= 5.0)

        dist_gps = haversine_distance_m(self.last_gps_pos[0], self.last_gps_pos[1], raw_lat, raw_lon)
        dt_gps = t_current - self.last_gps_time_s

        v_implied = 0.0
        if dist_gps > 0.3 and dt_gps > 0.05:
            v_implied = dist_gps / dt_gps
            self.last_gps_pos = (raw_lat, raw_lon)
            self.last_gps_time_s = t_current

        # =====================================================================
        # SENSOR INTEGRITY RULES: Evaluated when ARMED (even below 5m)
        # =====================================================================
        if is_armed_state:
            # RULE 3: GPS HEALTH & JAMMING
            is_gps_degraded = (fix_type < 3) or (satellites < 6) or (eph > 3.0)
            r3 = self.rule_states["R3_GPS_HEALTH"]

            if is_gps_degraded:
                r3.violation_count += 1
                r3.normal_count = 0
                if r3.violation_count >= r3.persistence_required:
                    r3.is_active = True
                    severity = AlertSeverity.CRITICAL if (fix_type < 2 or satellites < 4) else AlertSeverity.WARNING
                    alert = self.alert_mgr.process_violation(
                        rule_id="R3_GPS_HEALTH",
                        rule_name="GPS_Signal_Degradation",
                        severity=severity,
                        confidence=0.92,
                        description=f"GPS health degraded (Fix: {fix_type}, Sats: {satellites}, EPH: {eph:.2f}m).",
                        observed_value=float(satellites),
                        baseline_threshold=6.0,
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
                        baseline_threshold=6.0,
                        unit="satellites",
                    )
                    if alert:
                        emitted_alerts.append(alert)

            # RULE 5: GPS vs EKF POSITION DIVERGENCE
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

        # =====================================================================
        # AERODYNAMIC RULES: Require AIRBORNE state (Armed AND alt_rel >= 5m)
        # =====================================================================
        if not is_airborne:
            self.drift_window.clear()
            return emitted_alerts

        # RULE 1: KINEMATIC ANOMALY (Step Jumps)
        r1 = self.rule_states["R1_KINEMATIC"]
        is_crit = v_implied >= 55.0
        is_warn = v_implied >= 48.0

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
                    baseline_threshold=55.0 if is_crit else 48.0,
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
                    baseline_threshold=48.0,
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # RULE 2: SPEED DELTA (|Airspeed - Groundspeed|)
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

        # RULE 6: GPS VELOCITY TREND vs REPORTED GROUNDSPEED (Slow Drift)
        self.drift_window.append((t_current, raw_lat, raw_lon, groundspeed))

        while self.drift_window and (t_current - self.drift_window[0][0]) > self.drift_window_s:
            self.drift_window.popleft()

        r6 = self.rule_states["R6_DRIFT"]
        speed_trend_delta = 0.0

        if len(self.drift_window) >= 8:
            t_win_start, lat_start, lon_start, _ = self.drift_window[0]
            dt_win = t_current - t_win_start
            if dt_win >= 3.0:
                dist_win = haversine_distance_m(lat_start, lon_start, raw_lat, raw_lon)
                v_gps_win = dist_win / dt_win
                avg_groundspeed = sum(f[3] for f in self.drift_window) / len(self.drift_window)
                speed_trend_delta = abs(v_gps_win - avg_groundspeed)

                if speed_trend_delta > 4.5:
                    r6.violation_count += 1
                    r6.normal_count = 0
                    if r6.violation_count >= r6.persistence_required:
                        r6.is_active = True
                        severity = AlertSeverity.CRITICAL if speed_trend_delta >= 7.0 else AlertSeverity.WARNING
                        alert = self.alert_mgr.process_violation(
                            rule_id="R6_DRIFT",
                            rule_name="GPS_Velocity_Trend_Discrepancy",
                            severity=severity,
                            confidence=0.90,
                            description=f"GPS windowed velocity ({v_gps_win:.1f} m/s) differs from groundspeed ({avg_groundspeed:.1f} m/s) by {speed_trend_delta:.2f} m/s.",
                            observed_value=speed_trend_delta,
                            baseline_threshold=4.5,
                            unit="m/s",
                            consecutive_violations=r6.violation_count,
                            flight_time_s=t_current,
                            flight_context=ctx,
                            mitigation_hint="Slow GPS drift detected: displacement does not match aircraft groundspeed.",
                        )
                        if alert:
                            emitted_alerts.append(alert)
                else:
                    r6.normal_count += 1
                    if r6.normal_count >= r6.clearance_required and r6.is_active:
                        r6.is_active = False
                        r6.violation_count = 0
                        alert = self.alert_mgr.process_resolution(
                            rule_id="R6_DRIFT",
                            flight_time_s=t_current,
                            flight_context=ctx,
                            observed_value=speed_trend_delta,
                            baseline_threshold=4.5,
                            unit="m/s",
                        )
                        if alert:
                            emitted_alerts.append(alert)

        return emitted_alerts
