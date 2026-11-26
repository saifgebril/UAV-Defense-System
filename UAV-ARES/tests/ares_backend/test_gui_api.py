"""Tests for the dashboard adapter (src/ares_backend/gui_api.py) against real pipeline state."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from ares_backend.app import create_app
from ares_backend.gui_api import GuiAdapter, OperatorLog, risk_assessment

from conftest import make_pipeline, telemetry_record


def _event(alert_id, state, rule_id, severity, t, lat=-35.36, lon=149.16, description="test"):
    return {
        "alert_id": alert_id, "timestamp": t, "flight_time_s": t, "state": state,
        "rule_id": rule_id, "rule_name": rule_id.title(), "severity": severity, "confidence": 0.9,
        "description": description,
        "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": lat, "lon": lon,
                              "alt_rel_m": 60.0, "groundspeed_mps": 22.0},
        "metrics": {"observed_value": 1.0, "baseline_threshold": 0.5, "unit": "m/s",
                    "consecutive_violations": 1},
        "mitigation_hint": "", "source": "course_monitor",
    }


@pytest.fixture
def stack(config, tmp_path):
    pipe = make_pipeline(config)
    ops = OperatorLog(tmp_path / "ops" / "operator_actions.jsonl")
    adapter = GuiAdapter(pipe, ops, vehicle_id="UAV-01", provenance="demo")
    app = create_app(config, pipe, start_pipeline=False, gui_adapter=adapter)
    return pipe, adapter, TestClient(app), tmp_path


def test_snapshot_without_telemetry_or_alerts(stack):
    _, _, client, _ = stack
    body = client.get("/api/v1/snapshot").json()
    assert body["connection_state"] == "LIVE"
    assert body["incidents"] == []
    assert body["vehicle_state"] is None
    assert body["map_data"]["planned_route"] == [] or isinstance(body["map_data"]["planned_route"], list)


def test_telemetry_becomes_vehicle_state(stack):
    pipe, _, client, _ = stack
    pipe.store.set_telemetry(telemetry_record(0.0, lat=-35.3, lon=149.1, flight_mode="AUTO", armed=True,
                                              heading=91.0, alt_relative=60.0, groundspeed_fused=22.5))
    vs = client.get("/api/v1/snapshot").json()["vehicle_state"]
    assert vs["vehicle_id"] == "UAV-01"
    assert vs["mode"] == "AUTO"
    assert vs["armed"] is True
    assert vs["lat"] == -35.3 and vs["lon"] == 149.1
    assert vs["battery_pct"] is None            # not in the feed: must be null, never invented
    assert vs["link_state"] == "HEALTHY"


def test_real_flight_mode_is_shown_and_missing_mode_is_unknown(stack):
    pipe, _, client, _ = stack
    pipe.store.set_telemetry(telemetry_record(0.0, flight_mode="CIRCLE", armed=True))
    vs = client.get("/api/v1/snapshot").json()["vehicle_state"]
    assert vs["mode"] == "CIRCLE" and vs["flight_mode_raw"] == "CIRCLE"   # not hidden behind UNKNOWN
    pipe.store.set_telemetry(telemetry_record(1.0, flight_mode=None, armed=True))
    assert client.get("/api/v1/snapshot").json()["vehicle_state"]["mode"] == "UNKNOWN"


def test_warning_incident_is_grouped_and_acknowledgeable(stack):
    pipe, _, client, tmp = stack
    pipe.store.add_event(_event("ALT-1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", 1000.0))
    pipe.store.add_event(_event("ALT-1", "ACTIVE", "M1_COURSE_DEVIATION", "WARNING", 1003.0))
    incidents = client.get("/api/v1/snapshot").json()["incidents"]
    assert len(incidents) == 1
    inc = incidents[0]
    assert re.fullmatch(r"INC-\d{4}-\d{3,}", inc["incident_id"])
    assert inc["rule_id"] == "M1_COURSE_DEVIATION"       # M1-M4 allowed as approved
    assert inc["severity"] == "WARNING" and inc["status"] == "OPEN"
    assert len(inc["member_events"]) == 2
    assert inc["risk_assessment"]["experimental"] is True

    r = client.post(f"/api/v1/incidents/{inc['incident_id']}/acknowledge",
                    json={"operator_id": "OP-1"})
    assert r.status_code == 200
    assert r.json()["status"] == "ACKNOWLEDGED"
    assert r.json()["acknowledged_by"] == "OP-1"
    log = (tmp / "ops" / "operator_actions.jsonl").read_text(encoding="utf-8")
    assert "acknowledge" in log and "No command is sent to the aircraft" in log


def test_critical_incident_refuses_acknowledgement(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_event("ALT-2", "TRIGGERED", "M4_LINK_LOSS", "CRITICAL", 2000.0))
    inc_id = client.get("/api/v1/snapshot").json()["incidents"][0]["incident_id"]
    r = client.post(f"/api/v1/incidents/{inc_id}/acknowledge", json={"operator_id": "OP-1"})
    assert r.status_code == 409
    assert "Critical" in r.json()["detail"]


def test_decision_is_recorded_for_warning_only(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_event("ALT-3", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", 3000.0))
    inc_id = client.get("/api/v1/snapshot").json()["incidents"][0]["incident_id"]
    bad = client.post(f"/api/v1/incidents/{inc_id}/recommendation/decision",
                      json={"operator_id": "OP-1", "decision": "MAYBE"})
    assert bad.status_code == 422
    ok = client.post(f"/api/v1/incidents/{inc_id}/recommendation/decision",
                     json={"operator_id": "OP-1", "decision": "APPROVED"})
    assert ok.status_code == 200
    assert ok.json()["requested_action"]["decision"] == "APPROVED"


def test_unknown_incident_is_404(stack):
    _, _, client, _ = stack
    assert client.post("/api/v1/incidents/INC-2026-999/acknowledge",
                       json={"operator_id": "OP-1"}).status_code == 404


def test_audit_log_restores_acknowledgement_after_restart(stack, config):
    pipe, adapter, client, tmp = stack
    pipe.store.add_event(_event("ALT-4", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", 4000.0))
    inc_id = client.get("/api/v1/snapshot").json()["incidents"][0]["incident_id"]
    client.post(f"/api/v1/incidents/{inc_id}/acknowledge", json={"operator_id": "OP-9"})

    # Simulate a restart: new pipeline, same feed file, same audit log.
    pipe2 = make_pipeline(config)
    pipe2.store.add_event(_event("ALT-4", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", 4000.0))
    ops2 = OperatorLog(tmp / "ops" / "operator_actions.jsonl")
    adapter2 = GuiAdapter(pipe2, ops2, vehicle_id="UAV-01")
    inc = adapter2.incidents()[0]
    assert inc["incident_id"] == inc_id                  # same id from the registry
    assert inc["status"] == "ACKNOWLEDGED" and inc["acknowledged_by"] == "OP-9"


def test_risk_formula_matches_dashboard_definition():
    # Warning, no link outage, 15 s: A=0.5 -> 0.15; P=0.5 -> 0.075; raw 0.225 -> LOW
    r = risk_assessment("WARNING", False, 15.0)
    assert r["score"] == 0.225 and r["level"] == "LOW"
    assert r["components"] == {"A": 0.5, "C": 0.0, "S": 0.0, "P": 0.5}
    # Critical with link outage: 0.30 + 0.30 + 0 + 0.15 = 0.75 -> CRITICAL
    c = risk_assessment("CRITICAL", True, 60.0)
    assert c["level"] == "CRITICAL"
    # Critical alone with no duration: raw 0.30 -> floor applies to 0.50 -> HIGH
    f = risk_assessment("CRITICAL", False, 0.0)
    assert f["score"] == 0.5 and f["level"] == "HIGH" and f["safety_floor_applied"] is True
