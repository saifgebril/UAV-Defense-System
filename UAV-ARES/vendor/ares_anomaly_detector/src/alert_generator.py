"""
ARES Disruptor - Anomaly Detection Module
Alert Generator & Lifecycle Manager
"""

import json
import uuid
import time
from enum import Enum
from typing import Dict, Any, Optional


class AlertState(str, Enum):
    TRIGGERED = "TRIGGERED"
    ACTIVE = "ACTIVE"
    RESOLVED = "RESOLVED"


class AlertSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class Alert:
    def __init__(
        self,
        rule_id: str,
        rule_name: str,
        severity: AlertSeverity,
        state: AlertState,
        confidence: float,
        description: str,
        observed_value: float,
        baseline_threshold: float,
        unit: str,
        consecutive_violations: int,
        flight_time_s: float,
        flight_context: Dict[str, Any],
        mitigation_hint: str = "",
        alert_id: Optional[str] = None,
        wall_timestamp: Optional[float] = None,
    ):
        self.alert_id = alert_id or f"ALT-{uuid.uuid4().hex[:8].upper()}"
        self.timestamp = wall_timestamp or time.time()
        self.flight_time_s = round(flight_time_s, 2)
        self.state = state.value if isinstance(state, AlertState) else state
        self.rule_id = rule_id
        self.rule_name = rule_name
        self.severity = severity.value if isinstance(severity, AlertSeverity) else severity
        self.confidence = round(max(0.0, min(1.0, confidence)), 2)
        self.description = description
        self.telemetry_context = {
            "flight_mode": flight_context.get("flight_mode", "UNKNOWN"),
            "is_armed": int(flight_context.get("is_armed", 0)),
            "lat": round(float(flight_context.get("lat", 0.0)), 7),
            "lon": round(float(flight_context.get("lon", 0.0)), 7),
            "alt_rel_m": round(float(flight_context.get("alt_rel_m", 0.0)), 2),
            "groundspeed_mps": round(float(flight_context.get("groundspeed_mps", 0.0)), 2),
        }
        self.metrics = {
            "observed_value": round(float(observed_value), 3),
            "baseline_threshold": round(float(baseline_threshold), 3),
            "unit": unit,
            "consecutive_violations": consecutive_violations,
        }
        self.mitigation_hint = mitigation_hint

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "timestamp": self.timestamp,
            "flight_time_s": self.flight_time_s,
            "state": self.state,
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "severity": self.severity,
            "confidence": self.confidence,
            "description": self.description,
            "telemetry_context": self.telemetry_context,
            "metrics": self.metrics,
            "mitigation_hint": self.mitigation_hint,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


class AlertManager:
    def __init__(self, heartbeat_interval_s: float = 3.0):
        self.heartbeat_interval_s = heartbeat_interval_s
        self._active_alerts: Dict[str, Dict[str, Any]] = {}

    def process_violation(
        self,
        rule_id: str,
        rule_name: str,
        severity: AlertSeverity,
        confidence: float,
        description: str,
        observed_value: float,
        baseline_threshold: float,
        unit: str,
        consecutive_violations: int,
        flight_time_s: float,
        flight_context: Dict[str, Any],
        mitigation_hint: str = "",
    ) -> Optional[Alert]:
        now = flight_time_s

        if rule_id not in self._active_alerts:
            alert = Alert(
                rule_id=rule_id,
                rule_name=rule_name,
                severity=severity,
                state=AlertState.TRIGGERED,
                confidence=confidence,
                description=description,
                observed_value=observed_value,
                baseline_threshold=baseline_threshold,
                unit=unit,
                consecutive_violations=consecutive_violations,
                flight_time_s=flight_time_s,
                flight_context=flight_context,
                mitigation_hint=mitigation_hint,
            )
            self._active_alerts[rule_id] = {
                "alert_id": alert.alert_id,
                "first_triggered_s": now,
                "last_emitted_s": now,
                "rule_name": rule_name,
                "severity": severity,
            }
            return alert

        tracker = self._active_alerts[rule_id]
        if (now - tracker["last_emitted_s"]) >= self.heartbeat_interval_s:
            tracker["last_emitted_s"] = now
            return Alert(
                rule_id=rule_id,
                rule_name=rule_name,
                severity=severity,
                state=AlertState.ACTIVE,
                confidence=confidence,
                description=f"(Heartbeat) {description}",
                observed_value=observed_value,
                baseline_threshold=baseline_threshold,
                unit=unit,
                consecutive_violations=consecutive_violations,
                flight_time_s=flight_time_s,
                flight_context=flight_context,
                mitigation_hint=mitigation_hint,
                alert_id=tracker["alert_id"],
            )

        return None

    def process_resolution(
        self,
        rule_id: str,
        flight_time_s: float,
        flight_context: Dict[str, Any],
        observed_value: float,
        baseline_threshold: float,
        unit: str,
    ) -> Optional[Alert]:
        if rule_id not in self._active_alerts:
            return None

        tracker = self._active_alerts.pop(rule_id)
        return Alert(
            rule_id=rule_id,
            rule_name=tracker["rule_name"],
            severity=AlertSeverity.INFO,
            state=AlertState.RESOLVED,
            confidence=1.0,
            description=f"Condition returned to normal baseline ({observed_value:.2f} {unit} <= {baseline_threshold:.2f} {unit}).",
            observed_value=observed_value,
            baseline_threshold=baseline_threshold,
            unit=unit,
            consecutive_violations=0,
            flight_time_s=flight_time_s,
            flight_context=flight_context,
            mitigation_hint="Resume nominal mission monitoring.",
            alert_id=tracker["alert_id"],
        )

    def is_active(self, rule_id: str) -> bool:
        return rule_id in self._active_alerts
