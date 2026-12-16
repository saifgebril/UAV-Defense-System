from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from typing import Any

RESOLVED = "RESOLVED"
TRIGGER_EVIDENCE_KEYS = ("confidence", "description", "telemetry_context", "metrics", "mitigation_hint")
SEVERITY_ORDER = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}


class StateStore:
    """Thread-safe state shared by the pipeline thread and the API."""

    def __init__(self, max_alerts: int = 500, max_track_points: int = 2000, clock=time.time) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._max_alerts = max_alerts
        self._track: deque[list[float]] = deque(maxlen=max_track_points)
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.run_id = getattr(self, "run_id", 0) + 1
            self._telemetry: dict[str, Any] | None = None
            self._telemetry_at: float | None = None
            self.telemetry_seq = 0
            self._track.clear()
            self._episodes: OrderedDict[str, dict[str, Any]] = OrderedDict()
            self._events: deque[dict[str, Any]] = deque(maxlen=self._max_alerts * 4)
            self.event_seq = 0
            self.records_total = 0

    # -- telemetry -------------------------------------------------------------
    def set_telemetry(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._telemetry = record
            self._telemetry_at = self._clock()
            self.telemetry_seq += 1
            self.records_total += 1
            lat, lon = record.get("lat"), record.get("lon")
            if (isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and math.isfinite(lat) and math.isfinite(lon)
                    and not (lat == 0 and lon == 0)):
                self._track.append([round(lat, 7), round(lon, 7)])

    def telemetry(self) -> tuple[dict[str, Any] | None, float | None, int]:
        """(latest record, seconds since it arrived, sequence number)."""
        with self._lock:
            age = None if self._telemetry_at is None else max(0.0, self._clock() - self._telemetry_at)
            return self._telemetry, age, self.telemetry_seq

    def track(self, limit: int | None = None) -> list[list[float]]:
        with self._lock:
            points = list(self._track)
        return points[-limit:] if limit else points

    # -- alerts ----------------------------------------------------------------
    def add_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """Record one alert event and update its episode. Returns the stored event."""
        with self._lock:
            self.event_seq += 1
            stored = dict(event)
            stored["seq"] = self.event_seq
            self._events.append(stored)
            alert_id = str(stored.get("alert_id") or f"UNKNOWN-{self.event_seq}")
            episode = self._episodes.get(alert_id)
            state = stored.get("state")
            if episode is None:
                episode = {
                    "alert_id": alert_id,
                    "first_triggered_at": stored.get("timestamp"),
                    "first_flight_time_s": stored.get("flight_time_s"),
                    "event_count": 0,
                }
                self._episodes[alert_id] = episode
                while len(self._episodes) > self._max_alerts:
                    self._episodes.popitem(last=False)
            episode["event_count"] += 1
            previous_severity = episode.get("severity")
            for key in (
                "rule_id", "rule_name", "source", "confidence", "description", "telemetry_context",
                "metrics", "mitigation_hint", "affected_waypoint", "affected_waypoint_reason", "impact",
            ):
                if state == RESOLVED and key in TRIGGER_EVIDENCE_KEYS:
                    continue  # the RESOLVED event carries no measurement: keep what the trigger recorded
                if key in stored and stored[key] is not None:
                    episode[key] = stored[key]
            if state == RESOLVED and stored.get("description") is not None:
                episode["resolution_description"] = stored["description"]
            severity = stored.get("severity")
            if state == RESOLVED:
                severity = previous_severity or severity  # RESOLVED events carry INFO
            elif previous_severity and SEVERITY_ORDER.get(previous_severity, 0) > SEVERITY_ORDER.get(severity, 0):
                severity = previous_severity  # never downgrade while active
            episode["severity"] = severity
            episode["state"] = state
            episode["active"] = state != RESOLVED
            episode["last_update_at"] = stored.get("timestamp")
            episode["last_flight_time_s"] = stored.get("flight_time_s")
            if state == RESOLVED:
                episode["resolved_at"] = stored.get("timestamp")
            else:
                episode.pop("resolved_at", None)
            return stored

    def episode(self, alert_id: str) -> dict[str, Any] | None:
        with self._lock:
            episode = self._episodes.get(alert_id)
            return dict(episode) if episode else None

    def alerts(self, *, active: bool | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        """Alert episodes, newest first."""
        with self._lock:
            items = [dict(e) for e in self._episodes.values()]
        items.reverse()
        if active is not None:
            items = [e for e in items if e["active"] == active]
        return items[:limit] if limit else items

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for e in self._episodes.values() if e["active"])

    def events_and_episodes(self, limit: int = 100000) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Events and episodes (newest episode first) read under one lock, so they match each other."""
        with self._lock:
            return self.events_since(0, limit), self.alerts()

    def events_since(self, seq: int, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._events if e["seq"] > seq][:limit]
