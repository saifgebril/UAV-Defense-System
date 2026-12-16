"""GUI adapter: turns backend state into the dashboard data contract.

The dashboard (gui/src/dashboard) was built to docs/DASHBOARD_DATA_CONTRACT.md. This module
produces that shape from the backend's alert episodes, telemetry and track, and records
operator actions (acknowledgements and recommendation decisions) in an append-only audit log.

Safety: nothing here sends a command to the aircraft. Operator actions are recorded only.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

RESOLVED = "RESOLVED"
SEVERITY_RANK = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
A_FACTOR = {"CRITICAL": 1.0, "WARNING": 0.5, "INFO": 0.1}   # highest active severity (contract 2.1)
LINK_OUTAGE_AFTER_S = 3.0          # matches the monitor's link_loss_after_s default
STALE_AFTER_S = 5.0                # matches the monitor's stale_after_s default
RISK_DURATION_FULL_S = 30.0        # GUI calculateRiskScore: P saturates at 30 s


def iso(ts: float | None) -> str | None:
    """UTC ISO-8601 text, or None for a missing or unusable timestamp (NaN, inf, out of range).

    Never raises: one bad timestamp used to make every /api/v1/snapshot call fail with HTTP 500 (audit B-02).
    """
    if ts is None:
        return None
    try:
        return dt.datetime.fromtimestamp(float(ts), tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def system_status(status: dict[str, Any]) -> dict[str, Any]:
    """What actually loaded, in a form the dashboard can show (audit B-01).

    ``warnings`` is a list of plain sentences; an empty list means everything configured is loaded and no
    input was rejected. A module that is switched off on purpose is not a warning.
    """
    warnings: list[str] = []
    modules: dict[str, Any] = {}
    names = {"detector": "Rule detector (R1-R7)", "ml": "ML model", "mission_impact": "Mission impact"}
    for key, label in names.items():
        mod = status.get(key) or {"enabled": False}
        enabled = bool(mod.get("enabled"))
        loaded = bool(mod.get("loaded")) if enabled else False
        modules[key] = {"enabled": enabled, "loaded": loaded, "error": mod.get("error")}
        if enabled and not loaded:
            warnings.append(f"{label} NOT loaded: {mod.get('error') or 'unknown error'}. Its alerts are missing.")
        frame_errors = mod.get("frame_errors") or 0
        if enabled and loaded and frame_errors:
            warnings.append(f"{label} could not process {frame_errors} telemetry record(s): {mod.get('last_frame_error')}")
    gaps = (status.get("detector") or {}).get("input_gaps") or []
    modules["detector"]["input_gaps"] = gaps
    ingest = status.get("ingest") or {}
    rejected = (ingest.get("rejected_records") or 0) + (ingest.get("rejected_events") or 0)
    if rejected:
        warnings.append(f"{rejected} malformed telemetry record(s)/alert(s) were skipped: {ingest.get('last_reject')}")
    failing = {name: n for name, n in (ingest.get("detector_errors") or {}).items() if n}
    if failing:
        warnings.append(f"Detector call(s) failed and were skipped: {failing}. Last: {ingest.get('last_reject')}")
    beacon = status.get("beacon") or {}
    if beacon.get("enabled") and beacon.get("last_error"):
        warnings.append(f"Ground beacon to the onboard agent is failing: {beacon['last_error']}")
    if status.get("last_error"):
        warnings.append(f"Backend cycle error: {status['last_error']}")
    return {"ok": not warnings, "warnings": warnings, "modules": modules, "ingest": ingest}


def risk_assessment(severity: str, link_outage: bool, duration_s: float) -> dict[str, Any]:
    """Same formula and thresholds as the dashboard's calculateRiskScore (utils/calculations.js).

    EXPERIMENTAL. S (failing consistency checks) is not produced by the backend, so it is 0.
    The GUI describes this measure as "not a probability of attack".
    """
    a = A_FACTOR.get(severity, 0.0)
    c = 1.0 if link_outage else 0.0
    s = 0.0
    p = min(1.0, max(0.0, duration_s) / RISK_DURATION_FULL_S)
    raw = round(0.30 * a + 0.30 * c + 0.25 * s + 0.15 * p, 3)
    final = raw
    floor_applied = False
    if severity == "CRITICAL" and final < 0.50:
        final, floor_applied = 0.50, True
    level = "CRITICAL" if final >= 0.75 else "HIGH" if final >= 0.50 else "MEDIUM" if final >= 0.25 else "LOW"
    return {
        "score": round(final, 3),
        "rawScore": raw,
        "level": level,
        "formula": "R = 0.30 A + 0.30 C + 0.25 S + 0.15 P",
        "components": {"A": round(a, 2), "C": round(c, 2), "S": round(s, 2), "P": round(p, 2)},
        "safety_floor_applied": floor_applied,
        "experimental": True,
        "explanation": "EXPERIMENTAL, unvalidated. Operational concern measure, not a probability of attack. "
                       "S is not computed by the backend (0).",
    }


class OperatorLog:
    """Append-only JSON Lines audit log. Restores acknowledgements and decisions on restart."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()           # re-entrant: incident_id_for() calls append()
        self.acks: dict[str, dict[str, Any]] = {}
        self.decisions: dict[str, dict[str, Any]] = {}
        self.registry: dict[str, str] = {}       # incident key -> incident_id
        self.records: list[dict[str, Any]] = []
        self.skipped_lines = 0                   # damaged audit lines ignored at start-up
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                kind = rec.get("type")
                if kind == "incident_registered":
                    self.registry[rec["key"]] = rec["incident_id"]
                elif kind == "operator_action" and rec.get("action") == "acknowledge":
                    self.acks[rec["key"]] = rec
                elif kind == "operator_action" and rec.get("action") == "decision":
                    self.decisions[rec["key"]] = rec
            except (ValueError, KeyError, AttributeError):
                # A line cut off by a crash must not stop the backend from starting.
                self.skipped_lines += 1
                continue
            self.records.append(rec)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        record = {**record, "recorded_at_utc": iso(dt.datetime.now(dt.timezone.utc).timestamp())}
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.records.append(record)
        return record

    def incident_id_for(self, key: str, year: int) -> str:
        with self._lock:                         # atomic: two simultaneous polls must not share an id
            if key not in self.registry:
                number = len(self.registry) + 1
                incident_id = f"INC-{year}-{number:03d}"
                self.registry[key] = incident_id
                self.append({"type": "incident_registered", "key": key, "incident_id": incident_id,
                             "note": "Dashboard incident id assigned to a rule within one feed file."})
            return self.registry[key]


class AckBody(BaseModel):
    # The operator id is claimed by the client (there is no login yet). It is recorded as claimed.
    operator_id: str = Field(min_length=1, max_length=64)
    timestamp_utc: str | None = Field(default=None, max_length=40)   # client clock, kept for the audit only


class DecisionBody(BaseModel):
    operator_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(max_length=16)


class GuiAdapter:
    """Builds dashboard snapshots and handles operator actions for one pipeline."""

    def __init__(self, pipe: Any, ops: OperatorLog, *, vehicle_id: str = "UAV-01",
                 provenance: str = "demo", mission_file: Path | None = None) -> None:
        self.pipe = pipe
        self.ops = ops
        self.vehicle_id = vehicle_id
        self.provenance = provenance
        self.mission_file = mission_file
        self._route_cache: list[dict[str, Any]] | None = None
        self.route_error: str | None = None

    def _planned_route(self) -> list[dict[str, Any]]:
        """Mission waypoints for the map. Uses the mission-impact module when loaded, otherwise
        reads the mission file directly with the monitor's loader (cached)."""
        if self.pipe.impact is not None and self.pipe.impact.loaded:
            return self.pipe.impact.mission()
        if self.mission_file is None:
            return []
        if self._route_cache is None:
            try:
                from course_monitor.config import load_course
                course = load_course(self.mission_file)
                self._route_cache = [{"index": i, "name": wp.name, "lat": wp.lat, "lon": wp.lon, "alt_m": None}
                                     for i, wp in enumerate(course.waypoints)]
            except Exception as exc:  # a bad mission file must not break the dashboard
                self._route_cache = []
                self.route_error = f"{type(exc).__name__}: {exc}"
        return self._route_cache

    # -- helpers --------------------------------------------------------------------
    def _feed_key(self) -> str:
        """File name of the feed being replayed or monitored (not the full path, so the audit log
        still matches after the folder moves)."""
        feed = self.pipe.status().get("feed_file")
        return Path(feed).name if feed else "no-feed"

    def _rule_groups(self) -> dict[str, dict[str, Any]]:
        """Group backend events and episodes by rule id (dashboard grouping: vehicle + rule)."""
        events, episodes = self.pipe.store.events_and_episodes()
        groups: dict[str, dict[str, Any]] = {}
        for ev in events:
            rule = ev.get("rule_id") or "UNKNOWN"
            groups.setdefault(rule, {"events": [], "episodes": []})["events"].append(ev)
        for ep in episodes:
            rule = ep.get("rule_id") or "UNKNOWN"
            groups.setdefault(rule, {"events": [], "episodes": []})["episodes"].append(ep)
        return groups

    def _member_event(self, ev: dict[str, Any]) -> dict[str, Any]:
        metrics = ev.get("metrics") or {}
        unit = metrics.get("unit") or ""
        observed = metrics.get("observed_value")
        threshold = metrics.get("baseline_threshold")
        return {
            "event_id": f"EVT-{ev.get('seq')}",
            "timestamp_utc": iso(ev.get("timestamp")),
            "rule_id": ev.get("rule_id"),
            "severity": (ev.get("severity") or "INFO").upper(),
            "state": ev.get("state"),
            "value": "" if observed is None else f"{observed} {unit}".strip(),
            "threshold": "" if threshold is None else f"{threshold} {unit}".strip(),
            "description": ev.get("description") or "",
        }

    # -- snapshot -------------------------------------------------------------------
    def incidents(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        feed = self._feed_key()
        telemetry, _age, _seq = self.pipe.store.telemetry()
        # "Now" on the data's own timeline. A replayed recording carries its own timestamps (for example
        # 2027), so wall-clock time must never be mixed with event times.
        data_now = (telemetry or {}).get("timestamp")
        for rule, group in self._rule_groups().items():
            events = group["events"]
            episodes = group["episodes"]
            active = [e for e in episodes if e.get("active")]
            if not events or not episodes:
                continue
            key = f"{feed}|{self.vehicle_id}|{rule}"
            first_ts = min(e.get("timestamp") or 0 for e in events)
            last_ts = max(e.get("timestamp") or 0 for e in events)
            peak_severity = max((event_severity(e) for e in events), key=lambda s: SEVERITY_RANK[s])
            status = "OPEN" if active else RESOLVED
            ack = self.ops.acks.get(key)
            # Risk and the open incident use the severity of the ACTIVE alerts only (contract: "highest active event severity").
            active_ids = {e.get("alert_id") for e in active}
            active_severity = max((event_severity(e) for e in events if e.get("alert_id") in active_ids),
                                  default="INFO", key=lambda s: SEVERITY_RANK[s])
            severity = active_severity if active else peak_severity
            if active and ack and ack.get("severity") == "WARNING" and severity == "WARNING":
                ack_seq0 = ack.get("event_seq") or 0
                if not any(e.get("state") == "TRIGGERED" and (e.get("seq") or 0) > ack_seq0 for e in events):
                    status = "ACKNOWLEDGED"
            ref = active[0] if active else episodes[0]   # store.alerts() is newest first: describe the latest episode
            # Evidence comes from the last non-resolved event: a RESOLVED event carries no measurement.
            measured = [e for e in events if e.get("state") != RESOLVED]
            evidence_ev = measured[-1] if measured else events[-1]
            ctx = ref.get("telemetry_context") or {}
            lat, lon = ctx.get("lat"), ctx.get("lon")
            location = None
            if lat is not None and lon is not None and not (lat == 0 and lon == 0):
                location = {"lat": lat, "lon": lon, "alt_m": ctx.get("alt_rel_m"),
                            "area_label": (ref.get("affected_waypoint") or {}).get("name", "")}
            active_since = min((e.get("first_triggered_at") or first_ts for e in active), default=first_ts)
            link_outage = any(e.get("rule_id") == "M4_LINK_LOSS" for e in active)
            ref_now = data_now if isinstance(data_now, (int, float)) else last_ts
            duration = max(0.0, ref_now - active_since) if active else 0.0
            ack_seq = ack.get("event_seq") if ack else None
            decision = self.ops.decisions.get(key)
            impact = ref.get("impact") or ""
            year = dt.datetime.fromtimestamp(first_ts, dt.timezone.utc).year if first_ts else dt.datetime.now().year
            incident = {
                "incident_id": self.ops.incident_id_for(key, year),
                "schema_version": "1.0.0",
                "vehicle_id": self.vehicle_id,
                "rule_id": rule,
                "scenario_id": None,
                "type": ref.get("rule_name") or rule,
                "severity": severity,
                "peak_severity": peak_severity,
                "status": status,
                "title": ref.get("rule_name") or rule,
                "plain_explanation": (impact + " " if impact else "") + (ref.get("description") or ""),
                "first_detected_utc": iso(first_ts),
                "last_updated_utc": iso(last_ts),
                "location": location,
                # What the alert recorded about the aircraft when it fired. The link state at that moment is
                # not recorded, so it is left out (the dashboard shows "--").
                "vehicle_state_at_trigger": {
                    "mode": str(ctx.get("flight_mode")).upper() if ctx.get("flight_mode") else None,
                    "armed": None if ctx.get("is_armed") is None else bool(ctx.get("is_armed")),
                    "lat": lat, "lon": lon,
                    "alt_rel_m": ctx.get("alt_rel_m"), "groundspeed_mps": ctx.get("groundspeed_mps"),
                },
                "acknowledged_by": ack.get("operator_id") if ack else None,
                "acknowledged_at_utc": ack.get("timestamp_utc") if ack else None,
                "new_activity_since_ack": bool(ack_seq is not None and any((e.get("seq") or 0) > ack_seq for e in events)),
                "member_events": [self._member_event(e) for e in events],
                "detection_source": detection_source(events),
                "evidence": {
                    "rule_id": rule,
                    "logs": ml_feature_lines(evidence_ev),
                    "observed_value": (evidence_ev.get("metrics") or {}).get("observed_value"),
                    "threshold": (evidence_ev.get("metrics") or {}).get("baseline_threshold"),
                    "unit": (evidence_ev.get("metrics") or {}).get("unit") or "",
                    "time_utc": iso(last_ts),
                },
                "recommendation": {
                    "what_to_do": ("Review: " + impact) if impact else "Review the alert evidence and telemetry.",
                    "why": ref.get("description") or "",
                    "expected_effect": "Not provided by the backend.",
                    "risk_of_inaction": "Not provided by the backend.",
                },
                "requested_action": {
                    "action_id": "REVIEW_IMPACT",
                    "label": "Review mission impact",
                    "requires_approval": severity == "WARNING",
                    "decision": decision.get("decision") if decision else None,
                    "decided_by": decision.get("operator_id") if decision else None,
                    "decided_at_utc": decision.get("timestamp_utc") if decision else None,
                },
                "risk_assessment": risk_assessment(active_severity, link_outage, duration),
                "provenance": self.provenance,
            }
            out.append(incident)
        return out

    def vehicle_state(self) -> dict[str, Any] | None:
        telemetry, age, _ = self.pipe.store.telemetry()
        if telemetry is None:
            return None
        mode_raw = telemetry.get("flight_mode")
        active_rules = {e.get("rule_id") for e in self.pipe.store.alerts() if e.get("active")}
        if "M4_LINK_LOSS" in active_rules or (age is not None and age > LINK_OUTAGE_AFTER_S):
            link = "CRITICAL_OUTAGE"
        elif active_rules & {"M2_GPS_STALE", "M3_GPS_INVALID_FIX"}:
            link = "DEGRADED"
        else:
            link = "HEALTHY"
        return {
            "vehicle_id": self.vehicle_id,
            # ArduPlane has many modes (FBWA, CRUISE, CIRCLE...). Show the real one; only a missing mode is UNKNOWN.
            "mode": str(mode_raw).upper() if mode_raw else "UNKNOWN",
            "flight_mode_raw": mode_raw,
            "armed": bool(telemetry.get("armed")),
            "lat": telemetry.get("lat"),
            "lon": telemetry.get("lon"),
            "alt_rel_m": telemetry.get("alt_relative", telemetry.get("alt")),
            "groundspeed_mps": telemetry.get("groundspeed_fused", telemetry.get("groundspeed")),
            "heading_deg": telemetry.get("heading"),
            "battery_pct": None,              # not in the telemetry feed
            "link_state": link,
            "seconds_since_heartbeat": None if age is None else round(age, 2),
        }

    def map_data(self, incidents: list[dict[str, Any]]) -> dict[str, Any]:
        state = self.vehicle_state()
        route = self._planned_route()
        track = [{"lat": p[0], "lon": p[1]} for p in self.pipe.store.track(500)]
        first_open = next((i for i in incidents if i["status"] != RESOLVED and i["location"]), None)
        anomaly = None if first_open is None else {**first_open["location"], "label": first_open["rule_id"]}
        return {
            "current_uav": None if state is None else {"lat": state["lat"], "lon": state["lon"],
                                                       "heading_deg": state["heading_deg"]},
            "planned_route": [{"index": w["index"], "name": w["name"], "lat": w["lat"], "lon": w["lon"]}
                              for w in route],
            "actual_track": track,
            "anomaly_location": anomaly,
            "home_launch": None, "geofence_boundary": None, "photo_target": None, "twin_expected": None,
        }

    def snapshot(self) -> dict[str, Any]:
        incidents = self.incidents()
        return {
            "connection_state": "LIVE",
            "server_time_utc": iso(dt.datetime.now(dt.timezone.utc).timestamp()),
            "incidents": incidents,
            "vehicle_state": self.vehicle_state(),
            "map_data": self.map_data(incidents),
            "system_status": system_status(self.pipe.status()),
        }

    # -- operator actions (recorded only; never sent to the aircraft) ----------------
    def _find(self, incident_id: str) -> dict[str, Any]:
        for inc in self.incidents():
            if inc["incident_id"] == incident_id:
                return inc
        raise HTTPException(status_code=404, detail=f"Incident not found: {incident_id}")

    def acknowledge(self, incident_id: str, body: AckBody) -> dict[str, Any]:
        inc = self._find(incident_id)
        if inc["severity"] == "CRITICAL":
            raise HTTPException(status_code=409, detail="Critical incidents cannot be acknowledged or silenced.")
        if inc["severity"] != "WARNING":
            raise HTTPException(status_code=409, detail=f"Only Warnings can be acknowledged (severity {inc['severity']}).")
        if inc["status"] == RESOLVED:
            raise HTTPException(status_code=409, detail="Resolved incidents cannot be acknowledged.")
        key = f"{self._feed_key()}|{self.vehicle_id}|{inc['rule_id']}"
        now = dt.datetime.now(dt.timezone.utc).timestamp()
        record = self.ops.append({
            "type": "operator_action", "action": "acknowledge", "key": key,
            "incident_id": incident_id, "operator_id": body.operator_id,   # operator id is as claimed by the client
            "severity": inc["severity"],
            "event_seq": self.pipe.store.event_seq,                        # later events count as new activity
            "timestamp_utc": iso(now),                                     # server clock
            "client_timestamp_utc": body.timestamp_utc,                    # client clock, as claimed
            "note": "Operator acknowledgement recorded. No command is sent to the aircraft."})
        self.ops.acks[key] = record
        return self._find(incident_id)

    def decide(self, incident_id: str, body: DecisionBody) -> dict[str, Any]:
        inc = self._find(incident_id)
        action = inc["requested_action"]
        if not action or not action["requires_approval"]:
            raise HTTPException(status_code=409, detail=f"Incident {incident_id} does not require an approval decision.")
        if inc["status"] == RESOLVED:
            raise HTTPException(status_code=409, detail="Resolved incidents no longer accept a decision.")
        if body.decision not in ("APPROVED", "REJECTED"):
            raise HTTPException(status_code=422, detail="decision must be APPROVED or REJECTED.")
        key = f"{self._feed_key()}|{self.vehicle_id}|{inc['rule_id']}"
        now = dt.datetime.now(dt.timezone.utc).timestamp()
        record = self.ops.append({
            "type": "operator_action", "action": "decision", "key": key,
            "incident_id": incident_id, "operator_id": body.operator_id,
            "decision": body.decision, "timestamp_utc": iso(now),
            "note": "Operator decision recorded as advice. No command is sent to the aircraft."})
        self.ops.decisions[key] = record
        return self._find(incident_id)


SOURCE_LABELS = {
    "ares_detector": "Rule detector (R1-R7)",
    "ares_ml": "ML model",
    "course_monitor": "Course monitor (M1-M4)",
}


def detection_source(events: list[dict[str, Any]]) -> str:
    """Who raised this incident, for the operator: rules, the ML model or the course monitor."""
    sources = sorted({str(e.get("source") or "course_monitor") for e in events})
    return " + ".join(SOURCE_LABELS.get(src, src) for src in sources)


def ml_feature_lines(event: dict[str, Any]) -> list[str]:
    """For an ML alert: the features the score came from, the most abnormal first.

    Ranked by deviation from normal flight (in units of the feature's normal spread), not by raw value:
    raw values have different units (metres, m/s, satellites) and cannot be compared.
    """
    metrics = event.get("metrics") or {}
    features = metrics.get("features")
    if not isinstance(features, dict):
        return []
    dev = metrics.get("feature_deviation") if isinstance(metrics.get("feature_deviation"), dict) else {}
    def key(name: str) -> float:
        v = dev.get(name)
        return -abs(v) if isinstance(v, (int, float)) else 0.0
    lines = []
    for name in sorted(features, key=key):
        d = dev.get(name)
        lines.append(f"{name} = {features[name]}" + (f"  (deviation from normal: {d:+.2f})" if isinstance(d, (int, float)) else ""))
    return lines


def event_severity(event: dict[str, Any]) -> str:
    """Severity of one event. Unknown values are treated as INFO."""
    sev = str(event.get("severity") or "INFO").upper()
    return sev if sev in SEVERITY_RANK else "INFO"


def register_gui_routes(app: FastAPI, adapter: GuiAdapter) -> None:
    """Adds the dashboard's /api/v1 routes to the FastAPI app."""

    @app.get("/api/v1/snapshot")
    def snapshot() -> dict[str, Any]:
        return adapter.snapshot()

    @app.post("/api/v1/incidents/{incident_id}/acknowledge")
    def acknowledge(incident_id: str, body: AckBody) -> dict[str, Any]:
        return adapter.acknowledge(incident_id, body)

    @app.post("/api/v1/incidents/{incident_id}/recommendation/decision")
    def decide(incident_id: str, body: DecisionBody) -> dict[str, Any]:
        return adapter.decide(incident_id, body)
