"""Regression tests for the Sonnet quality review of the dashboard adapter."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ares_backend.app import create_app
from ares_backend.config import load_config
from ares_backend.gui_api import GuiAdapter, OperatorLog
from conftest import make_pipeline, telemetry_record

REPLAY_T0 = 1_800_000_000.0          # a replayed recording: timestamps far from the wall clock (2027)


def _ev(alert_id, state, rule, severity, t, observed=1.0):
    return {
        "alert_id": alert_id, "timestamp": t, "flight_time_s": t, "state": state, "rule_id": rule,
        "rule_name": rule, "severity": severity, "confidence": 0.9, "description": "d",
        "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": -35.3, "lon": 149.1,
                              "alt_rel_m": 60.0, "groundspeed_mps": 22.0},
        "metrics": {"observed_value": observed, "baseline_threshold": 0.5, "unit": "m",
                    "consecutive_violations": 1},
        "mitigation_hint": "", "source": "course_monitor",
    }


@pytest.fixture
def stack(config, tmp_path):
    pipe = make_pipeline(config)
    ops = OperatorLog(tmp_path / "ops.jsonl")
    adapter = GuiAdapter(pipe, ops)
    client = TestClient(create_app(config, pipe, start_pipeline=False, gui_adapter=adapter))
    return pipe, adapter, client, tmp_path


def _snap(client):
    return client.get("/api/v1/snapshot").json()


def test_new_activity_uses_event_order_not_wall_clock(stack):
    """Replay timestamps are in 2027; comparing them with the ack's wall-clock time was always 'new activity'."""
    pipe, _, client, _ = stack
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0))
    inc_id = _snap(client)["incidents"][0]["incident_id"]
    client.post(f"/api/v1/incidents/{inc_id}/acknowledge", json={"operator_id": "OP"})
    assert _snap(client)["incidents"][0]["new_activity_since_ack"] is False
    pipe.store.add_event(_ev("A1", "ACTIVE", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0 + 3))
    assert _snap(client)["incidents"][0]["new_activity_since_ack"] is True


def test_risk_duration_uses_the_data_timeline(stack):
    pipe, _, client, _ = stack
    pipe.store.set_telemetry(telemetry_record(REPLAY_T0 + 30.0, timestamp=REPLAY_T0 + 30.0))
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0))
    risk = _snap(client)["incidents"][0]["risk_assessment"]
    assert risk["components"]["P"] == 1.0            # 30 s on the recording's own clock, not 0


def test_resolved_critical_does_not_keep_a_high_risk(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "CRITICAL", REPLAY_T0))
    pipe.store.add_event(_ev("A1", "RESOLVED", "M1_COURSE_DEVIATION", "INFO", REPLAY_T0 + 5))
    inc = _snap(client)["incidents"][0]
    assert inc["status"] == "RESOLVED" and inc["severity"] == "CRITICAL"   # history is kept
    assert inc["risk_assessment"]["components"]["A"] == 0.1                # but nothing is active
    assert inc["risk_assessment"]["safety_floor_applied"] is False


def test_incident_ids_are_unique_under_concurrent_requests(tmp_path):
    ops = OperatorLog(tmp_path / "ops.jsonl")
    ids, errors = [], []

    def worker(n):
        try:
            ids.append(ops.incident_id_for(f"feed|UAV-01|RULE{n}", 2027))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(set(ids)) == 40


def test_damaged_audit_line_does_not_stop_start_up(tmp_path):
    path = tmp_path / "ops.jsonl"
    path.write_text(
        '{"type": "incident_registered", "key": "f|UAV-01|R1", "incident_id": "INC-2027-001"}\n'
        '{"type": "operator_action", "action": "acknowle',          # cut off by a crash
        encoding="utf-8")
    ops = OperatorLog(path)
    assert ops.skipped_lines == 1
    assert ops.registry == {"f|UAV-01|R1": "INC-2027-001"}


def test_operator_id_is_validated_and_ack_time_is_the_servers(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0))
    inc_id = _snap(client)["incidents"][0]["incident_id"]
    url = f"/api/v1/incidents/{inc_id}/acknowledge"
    assert client.post(url, json={"operator_id": ""}).status_code == 422
    assert client.post(url, json={"operator_id": "x" * 65}).status_code == 422
    ok = client.post(url, json={"operator_id": "OP", "timestamp_utc": "1999-01-01T00:00:00Z"})
    assert ok.status_code == 200
    assert not ok.json()["acknowledged_at_utc"].startswith("1999")      # a client cannot back-date the audit


def test_stale_telemetry_reports_link_outage(stack):
    pipe, _, client, _ = stack
    pipe.store.set_telemetry(telemetry_record(0.0))
    assert _snap(client)["vehicle_state"]["link_state"] == "HEALTHY"
    pipe.store._telemetry_at = time.time() - 10        # no record for 10 s
    vs = _snap(client)["vehicle_state"]
    assert vs["link_state"] == "CRITICAL_OUTAGE" and vs["seconds_since_heartbeat"] >= 10


def test_shipped_config_is_loopback_only_without_cross_origin_access():
    cfg = load_config(Path(__file__).resolve().parents[2] / "configs" / "backend.yaml")
    assert cfg.api.host == "127.0.0.1"
    assert cfg.api.cors_origins == ()


def test_cross_origin_page_gets_no_cors_permission(stack):
    _, _, client, _ = stack
    # The shared test config keeps the old open default, so build one from the shipped config instead.
    cfg = load_config(Path(__file__).resolve().parents[2] / "configs" / "backend.yaml")
    from conftest import make_pipeline as mk
    pipe = mk(cfg)
    app = create_app(cfg, pipe, start_pipeline=False)
    resp = TestClient(app).options("/api/reset", headers={"Origin": "https://evil.example",
                                                          "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in {k.lower() for k in resp.headers}


def test_resolved_incident_refuses_both_acknowledge_and_decision(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0))
    pipe.store.add_event(_ev("A1", "RESOLVED", "M1_COURSE_DEVIATION", "INFO", REPLAY_T0 + 5))
    inc_id = _snap(client)["incidents"][0]["incident_id"]
    assert client.post(f"/api/v1/incidents/{inc_id}/acknowledge", json={"operator_id": "OP"}).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc_id}/recommendation/decision",
                       json={"operator_id": "OP", "decision": "APPROVED"}).status_code == 409


def test_map_anomaly_and_trigger_state_come_from_the_data(stack):
    pipe, _, client, _ = stack
    pipe.store.add_event(_ev("A1", "TRIGGERED", "M1_COURSE_DEVIATION", "WARNING", REPLAY_T0))
    snap = _snap(client)
    assert snap["map_data"]["anomaly_location"]["label"] == "M1_COURSE_DEVIATION"   # not a fixed "R10 Jump"
    trig = snap["incidents"][0]["vehicle_state_at_trigger"]
    assert trig["mode"] == "AUTO" and trig["armed"] is True and trig["lat"] == -35.3
    assert "link_state" not in trig                       # unknown at trigger time: left out, never guessed
