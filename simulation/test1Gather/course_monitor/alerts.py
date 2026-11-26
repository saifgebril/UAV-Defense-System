"""Alert events raised by the course monitor itself.

The detector (``ares_anomaly_detector``) finds attacks in the *content* of the
telemetry. This module reports the monitor's own findings in the **same alert
shape** the detector uses (``alert_id``, ``state`` TRIGGERED/ACTIVE/RESOLVED,
``rule_id``, ``rule_name``, ``severity``, ``description``, ``telemetry_context``,
``metrics``, ``mitigation_hint``), so the API, the dashboard and the
mission-impact step can treat both sources the same way.

Rules (ids start with ``M`` to tell them from the detector's ``R`` rules):

=====================  ===========================================================
``M1_COURSE_DEVIATION``  cross-track error above the limit (with hysteresis)
``M2_GPS_STALE``         the GPS position is older than ``stale_after_s``
``M3_GPS_INVALID_FIX``   fix type below ``min_fix_type`` or unusable coordinates
``M4_LINK_LOSS``         no MAVLink message at all for ``link_loss_after_s``
=====================  ===========================================================

The wording of ``rule_name``/``description`` is deliberate: the mission-impact
classifier picks the alert type from those words (stale / invalid / heartbeat /
course ...), so keep them if you edit the texts.
"""
from __future__ import annotations

import json
import os
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SOURCE = "course_monitor"


@dataclass(frozen=True)
class Condition:
    """A rule that is currently violated."""

    severity: str  # INFO | WARNING | CRITICAL
    description: str
    observed: float
    threshold: float
    unit: str
    hint: str
    confidence: float = 0.9


RULE_NAMES = {
    "M1_COURSE_DEVIATION": "Course_Cross_Track_Deviation",
    "M2_GPS_STALE": "GPS_Position_Stale",
    "M3_GPS_INVALID_FIX": "GPS_Fix_Invalid",
    "M4_LINK_LOSS": "Telemetry_Link_Loss",
}


class _RuleState:
    def __init__(self) -> None:
        self.active = False
        self.alert_id = ""
        self.last_emit_s = 0.0
        self.count = 0
        self.episodes = 0


class AlertEmitter:
    def __init__(
        self,
        directory: Path | None,
        *,
        repeat_s: float = 30.0,
        history: int = 50,
        run_stamp: str | None = None,
    ) -> None:
        self._repeat_s = repeat_s
        self._states = {rule: _RuleState() for rule in RULE_NAMES}
        self._history: deque[dict[str, Any]] = deque(maxlen=max(1, history))
        self._jsonl = None
        self._latest_path: Path | None = None
        self.jsonl_path: Path | None = None
        self.events_emitted = 0
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            stamp = run_stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
            self.jsonl_path = directory / f"alerts_{stamp}.jsonl"
            self._latest_path = directory / "latest_alerts.json"
            self._jsonl = open(self.jsonl_path, "w", encoding="utf-8")
            self._write_latest()  # an empty list is a valid "no alerts yet"

    def is_active(self, rule_id: str) -> bool:
        return self._states[rule_id].active

    def observe(
        self,
        now_s: float,
        flight_time_s: float,
        wall_ts: float,
        conditions: dict[str, Condition | None],
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Update every rule and return the events (TRIGGERED/ACTIVE/RESOLVED) it produced."""
        events: list[dict[str, Any]] = []
        for rule_id, state in self._states.items():
            condition = conditions.get(rule_id)
            if condition is not None:
                if not state.active:
                    state.active = True
                    state.episodes += 1
                    state.count = 1
                    state.alert_id = f"MON-{rule_id.split('_')[0]}-{state.episodes:03d}"
                    state.last_emit_s = now_s
                    events.append(self._event(rule_id, state, "TRIGGERED", condition, flight_time_s, wall_ts, context))
                else:
                    state.count += 1
                    if now_s - state.last_emit_s >= self._repeat_s:
                        state.last_emit_s = now_s
                        events.append(self._event(rule_id, state, "ACTIVE", condition, flight_time_s, wall_ts, context))
            elif state.active:
                state.active = False
                events.append(self._event(rule_id, state, "RESOLVED", None, flight_time_s, wall_ts, context))
        for event in events:
            self._record(event)
        return events

    def _event(
        self,
        rule_id: str,
        state: _RuleState,
        kind: str,
        condition: Condition | None,
        flight_time_s: float,
        wall_ts: float,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        resolved = condition is None
        return {
            "alert_id": state.alert_id,
            "timestamp": round(wall_ts, 4),
            "flight_time_s": round(flight_time_s, 2),
            "state": kind,
            "rule_id": rule_id,
            "rule_name": RULE_NAMES[rule_id],
            "severity": "INFO" if resolved else condition.severity,
            "confidence": 1.0 if resolved else condition.confidence,
            "description": f"{RULE_NAMES[rule_id]} resolved." if resolved else condition.description,
            "telemetry_context": {
                "flight_mode": context.get("flight_mode") or "UNKNOWN",
                "is_armed": int(bool(context.get("is_armed"))),
                "lat": context.get("lat"),
                "lon": context.get("lon"),
                "alt_rel_m": context.get("alt_rel_m"),
                "groundspeed_mps": context.get("groundspeed_mps"),
            },
            "metrics": {
                "observed_value": None if resolved else round(condition.observed, 3),
                "baseline_threshold": None if resolved else round(condition.threshold, 3),
                "unit": "" if resolved else condition.unit,
                "consecutive_violations": state.count,
            },
            "mitigation_hint": "" if resolved else condition.hint,
            "source": SOURCE,
        }

    def _record(self, event: dict[str, Any]) -> None:
        self.events_emitted += 1
        self._history.append(event)
        if self._jsonl is not None:
            self._jsonl.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            self._jsonl.flush()
            self._write_latest()

    def _write_latest(self) -> None:
        if self._latest_path is None:
            return
        tmp = self._latest_path.with_name(self._latest_path.name + ".tmp")
        tmp.write_text(json.dumps(list(self._history), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(tmp, self._latest_path)

    def close(self) -> None:
        if self._jsonl is not None:
            try:
                self._jsonl.close()
            finally:
                self._jsonl = None
