"""
ARES Disruptor - Anomaly Detection Engine
Evaluates streaming UAV telemetry against kinematic & cyber-physical rules.
"""

import math
from typing import Dict, Any, List, Optional
from alert_generator import AlertManager, AlertSeverity, Alert


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates horizontal geodesic distance between two points in meters."""
    R = 6371000.0  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (math.sin(delta_phi / 2.0) ** 2 +
         math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c


def safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def safe_bool_int(val: Any) -> int:
    if isinstance(val, str):
        return 1 if val.strip().lower() in ("true", "1") else 0
    return 1 if bool(val) else 0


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
        self.prev_frame: Optional[Dict[str, Any]] = None

        self.rule_states = {
            "R1_KINEMATIC": RuleState(persistence_required=2, clearance_required=5),
            "R2_SPEED_DELTA": RuleState(persistence_required=5, clearance_required=5),
            "R3_GPS_HEALTH": RuleState(persistence_required=3, clearance_required=5),
            "R5_GPS_EKF_DIV": RuleState(persistence_required=4, clearance_required=5),
        }

    def _extract_context(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "flight_mode": row.get("flight_mode", "UNKNOWN"),
            "is_armed": safe_bool_int(row.get("is_armed", 0)),
            "lat": safe_float(row.get("gps_lat", 0.0)),
            "lon": safe_float(row.get("gps_lon", 0.0)),
            "alt_rel_m": safe_float(row.get("pos_rel_alt_m", 0.0)),
            "groundspeed_mps": safe_float(row.get("vfr_groundspeed_mps", 0.0)),
        }

    def process_frame(self, row: Dict[str, Any]) -> List[Alert]:
        emitted_alerts: List[Alert] = []
        t_current = safe_float(row.get("timestamp_s", 0.0))
        ctx = self._extract_context(row)

        if self.prev_frame is None:
            self.prev_frame = row
            return emitted_alerts

        dt = t_current - safe_float(self.prev_frame.get("timestamp_s", 0.0))
        if dt <= 0.001:
            return emitted_alerts

        # RULE 1: KINEMATIC ANOMALY (ArduPlane: Cruise ~22 m/s, Warn > 35 m/s, Crit > 50 m/s)
        prev_lat = safe_float(self.prev_frame.get("gps_lat", 0.0))
        prev_lon = safe_float(self.prev_frame.get("gps_lon", 0.0))
        curr_lat = safe_float(row.get("gps_lat", 0.0))
        curr_lon = safe_float(row.get("gps_lon", 0.0))

        dist_m = haversine_distance_m(prev_lat, prev_lon, curr_lat, curr_lon)
        v_implied = dist_m / dt

        r1 = self.rule_states["R1_KINEMATIC"]
        if v_implied > 35.0:
            r1.violation_count += 1
            r1.normal_count = 0
            if r1.violation_count >= r1.persistence_required:
                r1.is_active = True
                severity = AlertSeverity.CRITICAL if v_implied >= 50.0 else AlertSeverity.WARNING
                conf = min(1.0, 0.70 + (v_implied / 100.0) * 0.30)
                alert = self.alert_mgr.process_violation(
                    rule_id="R1_KINEMATIC",
                    rule_name="GPS_Kinematic_Implied_Velocity",
                    severity=severity,
                    confidence=conf,
                    description=f"Implied GPS velocity {v_implied:.1f} m/s exceeds threshold (dist: {dist_m:.1f}m in {dt:.2f}s).",
                    observed_value=v_implied,
                    baseline_threshold=35.0,
                    unit="m/s",
                    consecutive_violations=r1.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Suspected GPS position manipulation. Flag navigation integrity.",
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
                    baseline_threshold=35.0,
                    unit="m/s",
                )
                if alert:
                    emitted_alerts.append(alert)

        # RULE 2: SPEED DELTA (|Airspeed - Groundspeed| > 8.0 m/s)
        airspeed = safe_float(row.get("vfr_airspeed_mps", 0.0))
        groundspeed = safe_float(row.get("vfr_groundspeed_mps", 0.0))
        speed_delta = abs(airspeed - groundspeed)
        r2 = self.rule_states["R2_SPEED_DELTA"]

        if speed_delta > 8.0:
            r2.violation_count += 1
            r2.normal_count = 0
            if r2.violation_count >= r2.persistence_required:
                r2.is_active = True
                alert = self.alert_mgr.process_violation(
                    rule_id="R2_SPEED_DELTA",
                    rule_name="Airspeed_Groundspeed_Discrepancy",
                    severity=AlertSeverity.WARNING,
                    confidence=0.85,
                    description=f"Speed delta {speed_delta:.2f} m/s exceeds baseline limit.",
                    observed_value=speed_delta,
                    baseline_threshold=8.0,
                    unit="m/s",
                    consecutive_violations=r2.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="Check Pitot tube or wind sensor integrity.",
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

        # RULE 5: GPS vs EKF DIVERGENCE (Baseline Max was 16.2m -> Warn at 25.0m)
        gps_ekf_div = safe_float(row.get("gps_ekf_divergence_m", 0.0))
        r5 = self.rule_states["R5_GPS_EKF_DIV"]
        if gps_ekf_div > 25.0:
            r5.violation_count += 1
            r5.normal_count = 0
            if r5.violation_count >= r5.persistence_required:
                r5.is_active = True
                alert = self.alert_mgr.process_violation(
                    rule_id="R5_GPS_EKF_DIV",
                    rule_name="GPS_EKF_Position_Divergence",
                    severity=AlertSeverity.CRITICAL,
                    confidence=0.92,
                    description=f"GPS vs EKF divergence {gps_ekf_div:.2f}m exceeds threshold.",
                    observed_value=gps_ekf_div,
                    baseline_threshold=25.0,
                    unit="meters",
                    consecutive_violations=r5.violation_count,
                    flight_time_s=t_current,
                    flight_context=ctx,
                    mitigation_hint="GPS spoofing suspected. Cross-check inertial dead reckoning.",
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
                    observed_value=gps_ekf_div,
                    baseline_threshold=25.0,
                    unit="meters",
                )
                if alert:
                    emitted_alerts.append(alert)

        self.prev_frame = row
        return emitted_alerts
