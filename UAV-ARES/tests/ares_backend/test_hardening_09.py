"""Branch 09: backend fixes from the external review triage (GPT-10/11/12/13/16/17/26/27/28/29/30/32, NEW-01)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ares_backend.app import create_app
from ares_backend.gui_api import AckBody, GuiAdapter, OperatorLog
from ares_backend.pipeline import Pipeline
from ares_backend.store import StateStore
from ares_backend.tail import JsonlTailer
from conftest import StubDetector, StubImpact, alert_event, make_pipeline, telemetry_record, write_jsonl

T0 = 1_800_000_000.0


def _adapter(pipe, tmp_path):
    return GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"))


def _fast(**kw):
    return telemetry_record(0, groundspeed_fused=60.0, **kw)


class Boom:
    def process(self, record):
        raise RuntimeError("boom")

    def reset(self):
        pass

    def status(self):
        return {"enabled": True, "loaded": True}


# -- GPT-28: incident duration of an active episode counts from its trigger, not from 1970 ---------------------
def test_active_incident_duration_counts_from_first_trigger(config, tmp_path):
    pipe = make_pipeline(config)
    pipe.store.set_telemetry(telemetry_record(10))
    pipe.store.add_event(alert_event("A1", "TRIGGERED", severity="WARNING", t=0.0))
    inc = _adapter(pipe, tmp_path).incidents()[0]
    assert inc["risk_assessment"]["components"]["P"] == pytest.approx(0.33, abs=0.01)


# -- GPT-27: severity follows the active episodes; peak_severity keeps the history -----------------------------
def test_open_incident_severity_is_the_active_one_and_peak_is_kept(config, tmp_path):
    pipe = make_pipeline(config)
    pipe.store.add_event(alert_event("A1", "TRIGGERED", severity="CRITICAL", t=1.0))
    pipe.store.add_event(alert_event("A1", "RESOLVED", severity="INFO", t=2.0))
    pipe.store.add_event(alert_event("A2", "TRIGGERED", severity="WARNING", t=3.0))
    inc = _adapter(pipe, tmp_path).incidents()[0]
    assert inc["severity"] == "WARNING" and inc["peak_severity"] == "CRITICAL" and inc["status"] == "OPEN"
    pipe.store.add_event(alert_event("A2", "RESOLVED", severity="INFO", t=4.0))
    inc = _adapter(pipe, tmp_path).incidents()[0]
    assert inc["severity"] == "CRITICAL" and inc["peak_severity"] == "CRITICAL" and inc["status"] == "RESOLVED"


# -- GPT-26: an acknowledgement does not carry over to a new episode ------------------------------------------
def test_ack_does_not_cover_a_new_episode(config, tmp_path):
    pipe = make_pipeline(config)
    adapter = _adapter(pipe, tmp_path)
    pipe.store.add_event(alert_event("A1", "TRIGGERED", severity="WARNING", t=1.0))
    inc = adapter.incidents()[0]
    assert adapter.acknowledge(inc["incident_id"], AckBody(operator_id="OP-1"))["status"] == "ACKNOWLEDGED"
    pipe.store.add_event(alert_event("A1", "ACTIVE", severity="WARNING", t=2.0))
    assert adapter.incidents()[0]["status"] == "ACKNOWLEDGED"        # a repeat of the same episode keeps it
    pipe.store.add_event(alert_event("A1", "RESOLVED", severity="INFO", t=3.0))
    pipe.store.add_event(alert_event("A2", "TRIGGERED", severity="WARNING", t=4.0))
    assert adapter.incidents()[0]["status"] == "OPEN"


# -- GPT-12: evicted episodes must not crash the snapshot -------------------------------------------------------
def test_incident_without_episodes_is_skipped(config, tmp_path):
    pipe = Pipeline(config, detector=StubDetector(), impact=StubImpact(), store=StateStore(1, 100))
    pipe.store.add_event(alert_event("A1", "TRIGGERED", rule_id="R1_KINEMATIC", t=1.0))
    pipe.store.add_event(alert_event("A2", "TRIGGERED", rule_id="R2_OTHER", t=2.0))
    events, episodes = pipe.store.events_and_episodes()
    assert len(events) == 2 and len(episodes) == 1
    incidents = _adapter(pipe, tmp_path).incidents()
    assert [i["rule_id"] for i in incidents] == ["R2_OTHER"]


# -- GPT-10: one detector failing does not skip the other -------------------------------------------------------
def test_failing_rule_detector_does_not_skip_ml(config):
    pipe = Pipeline(config, detector=Boom(), ml=StubDetector(), impact=StubImpact())
    write_jsonl(config.feed_dir / "telemetry_feed_a.jsonl", [_fast()])
    pipe.step()
    assert "ALT-STUB" in {a["alert_id"] for a in pipe.store.alerts()}
    ingest = pipe.status()["ingest"]
    assert ingest["detector_errors"] == {"rules": 1, "ml": 0} and ingest["rejected_records"] == 0


# -- GPT-11: step() and reset() hold the pipeline lock ---------------------------------------------------------
def test_step_and_reset_hold_the_pipeline_lock(config):
    seen = []

    class Probe(StubDetector):
        def process(self, record):
            seen.append(("process", pipe._lock._is_owned()))
            return []

        def reset(self):
            seen.append(("reset", pipe._lock._is_owned()))

    pipe = Pipeline(config, detector=Probe(), impact=StubImpact())
    write_jsonl(config.feed_dir / "telemetry_feed_a.jsonl", [telemetry_record(0)])
    pipe.step()
    pipe.reset()
    assert seen == [("process", True), ("reset", True)]


# -- GPT-16: a line that is not valid UTF-8 is counted and skipped --------------------------------------------
def test_tailer_skips_undecodable_lines(tmp_path):
    (tmp_path / "x_1.jsonl").write_bytes(b'\x80\x81\n{"ok": 1}\n')
    tail = JsonlTailer(tmp_path, "x_*.jsonl")
    records, _ = tail.poll()
    assert records == [{"ok": 1}] and tail.bad_lines == 1


# -- GPT-29 / GPT-30: validated timestamp is stored as a float; NaN/inf become missing values -----------------
def test_timestamp_string_is_stored_as_float_and_nan_becomes_none(config):
    pipe = make_pipeline(config)
    rec = telemetry_record(0, timestamp=str(T0 + 5), groundspeed_fused=float("nan"), airspeed=float("inf"))
    write_jsonl(config.feed_dir / "telemetry_feed_a.jsonl", [rec])
    pipe.step()
    stored, _, _ = pipe.store.telemetry()
    assert stored["timestamp"] == T0 + 5 and isinstance(stored["timestamp"], float)
    assert stored["groundspeed_fused"] is None and stored["airspeed"] is None
    json.dumps(stored, allow_nan=False)


def test_non_finite_position_is_not_added_to_the_track():
    store = StateStore()
    store.set_telemetry({"lat": float("nan"), "lon": 1.0})
    store.set_telemetry({"lat": float("inf"), "lon": 1.0})
    store.set_telemetry({"lat": 1.0, "lon": 2.0})
    assert store.track() == [[1.0, 2.0]]


# -- NEW-01: a RESOLVED event keeps the trigger evidence ------------------------------------------------------
def test_resolved_event_does_not_overwrite_trigger_evidence():
    store = StateStore()
    store.add_event(alert_event("A1", "TRIGGERED", description="trigger text", t=1.0))
    resolved = alert_event("A1", "RESOLVED", severity="INFO", description="back to normal", t=2.0)
    resolved["metrics"] = {"observed_value": 1.0}
    resolved["confidence"] = 0.1
    store.add_event(resolved)
    ep = store.episode("A1")
    assert ep["description"] == "trigger text" and ep["metrics"]["observed_value"] == 80.0
    assert ep["confidence"] == 0.9 and ep["mitigation_hint"] == "Kinematic jump detected."
    assert ep["telemetry_context"]["lat"] == -35.362
    assert ep["resolution_description"] == "back to normal" and ep["active"] is False


# -- GPT-32 / GPT-13: websocket ----------------------------------------------------------------------------
def test_websocket_rejects_a_foreign_origin(config):
    pipe = make_pipeline(config)
    client = TestClient(create_app(config, pipe, start_pipeline=False))
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}):
            pass
    assert exc.value.code == 1008
    with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_event_inserted_while_the_first_snapshot_is_built_is_not_lost(config):
    pipe = make_pipeline(config)
    real_status = pipe.status
    inserted = []

    def status_and_insert():
        if not inserted:
            inserted.append(pipe.store.add_event(alert_event("LATE", "TRIGGERED", t=5.0)))
        return real_status()

    pipe.status = status_and_insert
    client = TestClient(create_app(config, pipe, start_pipeline=False))
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        got = [ws.receive_json() for _ in range(3)]
    assert any(m["type"] == "alert" and m["event"]["alert_id"] == "LATE" for m in got)