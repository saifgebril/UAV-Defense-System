# UAV Defense Platform Ground Dashboard — Data Contract Specification

**Document Version**: 1.0.0-PROPOSED  
**Reference Specification**: *UAV Defense Platform — Complete Specification v2.0* (§8, §9, §10, §11, §13, §14)  
**Status**: PROPOSED data contract for reconciliation between the Ground Station Dashboard and the Ground Node backend (Node 3: ingestion, rule engine, risk engine, SQLite forensic archive, arbiter audit log).

---

## 1. General Principles

1. **Deterministic UTC Timestamps**: All timestamps must be ISO 8601 UTC strings (`YYYY-MM-DDTHH:mm:ss.sssZ`) or epoch milliseconds.
2. **Explicit Provenance**: Every entity carries a `provenance` tag indicating data origin:
   - `"demo"`: Built-in scenario fixtures for offline testing.
   - `"live"`: Telemetry originating from physical radio or ArduPilot SITL flight controller.
   - `"simulated-red-team"`: Injected attack scenario from lab Node 2 (e.g. RT01–RT11, GS1–GS4).
3. **Single Vehicle Scope with Multi-Vehicle Readiness**: Single vehicle operations (`vehicle_id: "UAV-01"`), but all schemas mandate `vehicle_id`.
4. **No Null-Zero Conflation**: Missing data is explicitly `null` (or omitted), never represented as `0`. Stale data includes freshness metadata (`last_updated_utc`, `staleness_sec`).
5. **Pre-Grouped Incidents**: Per spec §14.2, the backend groups related individual events into a unified incident to prevent operator alert fatigue. The GUI consumes pre-grouped incidents containing the collection of contributing member events.

---

## 2. JSON Schema Definitions

### 2.1 Incident Schema (`urn:uav-defense:schema:incident:v1`)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Incident",
  "type": "object",
  "required": [
    "schema_version",
    "incident_id",
    "vehicle_id",
    "rule_id",
    "type",
    "severity",
    "title",
    "plain_explanation",
    "first_detected_utc",
    "last_updated_utc",
    "status",
    "requested_action",
    "provenance",
    "member_events",
    "risk_assessment"
  ],
  "properties": {
    "schema_version": { "type": "string", "enum": ["1.0.0"] },
    "incident_id": { "type": "string", "pattern": "^INC-[0-9]{4}-[0-9]{3,}$" },
    "vehicle_id": { "type": "string", "default": "UAV-01" },
    "rule_id": { "type": "string", "pattern": "^R(0[1-9]|1[0-6])$" },
    "scenario_id": { "type": "string", "description": "e.g. RT01, RT05, GS1, MS1" },
    "type": { "type": "string", "description": "Human-readable category, e.g. 'Position Jump', 'Heartbeat Loss', 'Route Deviation'" },
    "severity": { "type": "string", "enum": ["CRITICAL", "WARNING", "INFO"] },
    "title": { "type": "string" },
    "plain_explanation": { "type": "string" },
    "first_detected_utc": { "type": "string", "format": "date-time" },
    "last_updated_utc": { "type": "string", "format": "date-time" },
    "location": {
      "type": "object",
      "required": ["lat", "lon"],
      "properties": {
        "lat": { "type": "number", "minimum": -90, "maximum": 90 },
        "lon": { "type": "number", "minimum": -180, "maximum": 180 },
        "alt_m": { "type": "number" },
        "area_label": { "type": "string" }
      }
    },
    "status": {
      "type": "string",
      "enum": ["OPEN", "ACKNOWLEDGED", "RESOLVED", "INFO_ONLY"]
    },
    "acknowledged_by": { "type": ["string", "null"] },
    "acknowledged_at_utc": { "type": ["string", "null"], "format": "date-time" },
    "new_activity_since_ack": { "type": "boolean", "default": false },
    "requested_action": {
      "type": "object",
      "required": ["label", "requires_approval", "action_id"],
      "properties": {
        "action_id": { "type": "string" },
        "label": { "type": "string" },
        "requires_approval": { "type": "boolean" },
        "decision": { "type": ["string", "null"], "enum": [null, "APPROVED", "REJECTED"] },
        "decided_by": { "type": ["string", "null"] },
        "decided_at_utc": { "type": ["string", "null"], "format": "date-time" }
      }
    },
    "recommendation": {
      "type": "object",
      "required": ["what_to_do", "why", "expected_effect", "risk_of_inaction"],
      "properties": {
        "what_to_do": { "type": "string" },
        "why": { "type": "string" },
        "expected_effect": { "type": "string" },
        "risk_of_inaction": { "type": "string" }
      }
    },
    "member_events": {
      "type": "array",
      "items": { "$ref": "#/$defs/MemberEvent" }
    },
    "evidence": {
      "type": "object",
      "properties": {
        "rule_id": { "type": "string" },
        "observed_value": { "type": "string" },
        "threshold": { "type": "string" },
        "time_utc": { "type": "string", "format": "date-time" },
        "logs": {
          "type": "array",
          "items": { "type": "string" }
        },
        "telemetry_rows": {
          "type": "array",
          "items": { "type": "object" }
        },
        "photo_record": { "$ref": "#/$defs/PhotoRecord" }
      }
    },
    "risk_assessment": { "$ref": "#/$defs/RiskAssessment" },
    "vehicle_state_at_trigger": { "$ref": "#/$defs/VehicleState" },
    "provenance": { "type": "string", "enum": ["demo", "live", "simulated-red-team"] }
  },
  "$defs": {
    "MemberEvent": {
      "type": "object",
      "required": ["event_id", "timestamp_utc", "rule_id", "severity", "value", "threshold", "description"],
      "properties": {
        "event_id": { "type": "string" },
        "timestamp_utc": { "type": "string", "format": "date-time" },
        "rule_id": { "type": "string" },
        "severity": { "type": "string", "enum": ["CRITICAL", "WARNING", "INFO"] },
        "value": { "type": "string" },
        "threshold": { "type": "string" },
        "description": { "type": "string" }
      }
    },
    "PhotoRecord": {
      "type": "object",
      "required": ["photo_id", "timestamp_utc", "target_lat", "target_lon", "actual_lat", "actual_lon", "position_error_m", "altitude_m", "image_hash"],
      "properties": {
        "photo_id": { "type": "string" },
        "timestamp_utc": { "type": "string", "format": "date-time" },
        "target_lat": { "type": "number" },
        "target_lon": { "type": "number" },
        "actual_lat": { "type": "number" },
        "actual_lon": { "type": "number" },
        "position_error_m": { "type": "number" },
        "altitude_m": { "type": "number" },
        "image_hash": { "type": "string" },
        "simulated_image_type": { "type": "string", "enum": ["THERMAL_TARGET", "EO_RECON", "GLITCH_SENSOR"] }
      }
    },
    "RiskAssessment": {
      "type": "object",
      "required": ["score", "level", "formula", "components", "explanation", "limitation_note"],
      "properties": {
        "score": { "type": "number", "minimum": 0, "maximum": 1 },
        "level": { "type": "string", "enum": ["LOW", "MEDIUM", "HIGH", "CRITICAL"] },
        "formula": { "type": "string", "const": "R = 0.30 A + 0.30 C + 0.25 S + 0.15 P" },
        "components": {
          "type": "object",
          "required": ["A", "C", "S", "P"],
          "properties": {
            "A": { "type": "number", "description": "Highest active event severity (0.1, 0.5, 1.0)" },
            "C": { "type": "number", "description": "Communication link factor (0.0, 0.5, 1.0)" },
            "S": { "type": "number", "description": "Fraction of failing consistency checks (0.0 to 1.0)" },
            "P": { "type": "number", "description": "Worst active condition duration factor (0.0 to 1.0)" }
          }
        },
        "safety_floor_applied": { "type": "boolean" },
        "explanation": { "type": "string" },
        "limitation_note": {
          "type": "string",
          "const": "Operational concern measure inside the simulation — not a probability of attack."
        }
      }
    },
    "VehicleState": {
      "type": "object",
      "required": ["vehicle_id", "mode", "armed", "alt_rel_m", "groundspeed_mps", "heading_deg", "battery_pct", "link_state"],
      "properties": {
        "vehicle_id": { "type": "string" },
        "mode": { "type": "string", "enum": ["AUTO", "GUIDED", "RTL", "MANUAL", "LOITER", "UNKNOWN"] },
        "armed": { "type": "boolean" },
        "lat": { "type": "number" },
        "lon": { "type": "number" },
        "alt_rel_m": { "type": "number" },
        "groundspeed_mps": { "type": "number" },
        "heading_deg": { "type": "number" },
        "battery_pct": { "type": "number" },
        "return_energy_needed_pct": { "type": "number" },
        "energy_margin_pct": { "type": "number" },
        "link_state": { "type": "string", "enum": ["HEALTHY", "DEGRADED", "CRITICAL_OUTAGE", "RECOVERING"] },
        "seconds_since_heartbeat": { "type": "number" },
        "last_telemetry_utc": { "type": "string", "format": "date-time" }
      }
    }
  }
}
```

---

### 2.1b System status in the snapshot (`GET /api/v1/snapshot` → `system_status`, added in branch 08)

Tells the operator whether the detection modules actually run. Show `warnings` prominently (for example a red bar in the top bar) whenever `ok` is `false`; never show "LIVE" as if all were well when a module is missing.

```json
"system_status": {
  "ok": false,
  "warnings": ["Rule detector (R1-R7) NOT loaded: FileNotFoundError: ... Its alerts are missing."],
  "modules": {
    "detector":       {"enabled": true, "loaded": false, "error": "FileNotFoundError: ...", "input_gaps": ["..."]},
    "ml":             {"enabled": true, "loaded": true,  "error": null},
    "mission_impact": {"enabled": true, "loaded": true,  "error": null}
  },
  "ingest": {"rejected_records": 0, "rejected_events": 0, "last_reject": null}
}
```

- `warnings` is empty when everything configured is loaded and no input was rejected. A module switched off on purpose (`enabled: false`) is not a warning.
- `input_gaps` is informational (rules the live feed cannot feed, e.g. R7 without roll/pitch); it does not make `ok` false.
- `ingest` counts telemetry records and alerts that were malformed (bad timestamp, wrong types) and skipped.

### 2.2 Operator Decision Contracts

#### Warning Acknowledgement (`POST /api/v1/incidents/{incident_id}/acknowledge`)
- **Request Body**:
  ```json
  {
    "operator_id": "operator_alpha",
    "timestamp_utc": "2026-11-18T00:30:00.000Z",
    "notes": "Observed drift; notifying flight supervisor"
  }
  ```
- **Rules & Guard**:
  - If `incident.severity === 'CRITICAL'`: **HTTP 403 Forbidden**. Message: `"Critical incidents cannot be acknowledged or silenced."`
  - If `incident.severity === 'WARNING'`: Success. Changes status to `"ACKNOWLEDGED"`, creates audit record.

#### Recommendation Decision (`POST /api/v1/incidents/{incident_id}/recommendation/decision`)
- **Request Body**:
  ```json
  {
    "operator_id": "operator_alpha",
    "decision": "APPROVED",
    "timestamp_utc": "2026-11-18T00:30:00.000Z",
    "action_id": "ACT-RT05-MODE-CONFIRM",
    "rationale": "Mode switch acknowledged as unexpected; maintaining surveillance."
  }
  ```
- **Rules**:
  - Non-critical actions only (e.g. logging tags, secondary sensor mode, manual telemetry poll request).
  - Strictly forbidden from issuing flight commands (RTL, arm/disarm, waypoint changes).

---

### 2.3 Audit Log Entry Schema

```json
{
  "audit_id": "AUD-20261118-0012",
  "timestamp_utc": "2026-11-18T00:30:00.000Z",
  "operator_id": "operator_alpha",
  "incident_id": "INC-2026-002",
  "action_type": "ACKNOWLEDGE_WARNING",
  "details": "Operator acknowledged Warning R16: Route Deviation",
  "provenance": "demo"
}
```

---

### 2.4 WebSocket Real-Time Message Contract

Endpoint: `ws://127.0.0.1:8000/ws`  
Frames are JSON strings matching:
```json
{
  "type": "TELEMETRY_UPDATE" | "INCIDENT_NEW" | "INCIDENT_UPDATE" | "COMM_STATE_CHANGE" | "RISK_UPDATE",
  "timestamp_utc": "2026-11-18T00:30:00.000Z",
  "data": { ... }
}
```
If WebSocket disconnects or fails:
- Dashboard status transitions to `STALE` if cached data exists, or `DISCONNECTED`.
- Data age is calculated live (`Date.now() - last_received_time`) and displayed in the top bar. Missing values remain `null`, never defaulted to `0`.
