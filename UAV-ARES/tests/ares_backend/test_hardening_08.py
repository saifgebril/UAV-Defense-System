"""Branch 08: fixes for audit findings B-01, B-02, B-03 and B-05 (docs/FULL_CODE_AUDIT.md)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ares_backend.app import create_app
from ares_backend.gui_api import GuiAdapter, OperatorLog, iso
from conftest import StubDetector, alert_event, make_pipeline, telemetry_record, write_jsonl


class NotLoadedDetector(StubDetector):
    def status(self) -> dict:
        return {"enabled": True, "loaded": False, "error": "No module named 'detection'", "frame_errors": 0}


def _client(pipe, tmp_path):
    adapter = GuiAdapter(pipe, OperatorLog(tmp_path / "ops.jsonl"))
    return TestClient(create_app(pipe.config, pipe, start_pipeline=False, gui_adapter=adapter))


def _alert_ids(pipe) -> set[str]:
    return {a["alert_id"] for a in pipe.store.alerts()}


# -- B-03: one malformed event must not lose the alerts after it -------------------------------------------
def test_malformed_event_is_skipped_and_later_alerts_survive(config, tmp_path):
    pipe = make_pipeline(config)
    bad_repeat = alert_event("A1", "ACTIVE")
    bad_repeat["severity"] = ["not", "hashable"]          # the shape that aborted the whole cycle in audit3
    events = [alert_event("A1", "TRIGGERED"), bad_repeat,
              alert_event("LINK-1", "TRIGGERED", "M4_LINK_LOSS", t=12.0, source="course_monitor")]
    write_jsonl(config.feed_dir / "alerts_a.jsonl", events)
    pipe.step()
    assert "LINK-1" in _alert_ids(pipe)                    # the CRITICAL link loss after the bad event is kept
    ingest = pipe.status()["ingest"]
    assert ingest["rejected_events"] == 1 and "event" in ingest["last_reject"]


def test_a_failing_record_does_not_stop_the_records_after_it(config):
    pipe = make_pipeline(config)
    write_jsonl(config.feed_dir / "telemetry_feed_a.jsonl",
                [telemetry_record(0), telemetry_record(1, timestamp="garbage"), telemetry_record(2)])
    pipe.step()
    assert pipe.store.records_total == 2
    assert pipe.status()["ingest"]["rejected_records"] == 1


# -- B-02: a NaN / absurd timestamp must not break the snapshot ----------------------------------------------
@pytest.mark.parametrize("bad_ts", [float("nan"), float("inf"), -5.0, 1e20])
def test_bad_timestamp_event_is_rejected_and_snapshot_still_works(config, tmp_path, bad_ts):
    pipe = make_pipeline(config)
    bad = alert_event("BAD", "TRIGGERED")
    bad["timestamp"] = bad_ts
    write_jsonl(config.feed_dir / "alerts_a.jsonl", [bad, alert_event("GOOD", "TRIGGERED", t=11.0)])
    pipe.step()
    assert _alert_ids(pipe) == {"GOOD"}
    resp = _client(pipe, tmp_path).get("/api/v1/snapshot")
    assert resp.status_code == 200
    assert resp.json()["system_status"]["ingest"]["rejected_events"] == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 1e20, "x"])
def test_iso_never_raises(value):
    assert iso(value) is None


# -- B-01: a detector that failed to load must be visible in the snapshot ------------------------------------
def test_snapshot_reports_a_detector_that_did_not_load(config, tmp_path):
    pipe = make_pipeline(config, detector=NotLoadedDetector())
    status = _client(pipe, tmp_path).get("/api/v1/snapshot").json()["system_status"]
    assert status["ok"] is False
    assert status["modules"]["detector"] == {"enabled": True, "loaded": False,
                                             "error": "No module named 'detection'", "input_gaps": []}
    assert any("Rule detector (R1-R7) NOT loaded" in w for w in status["warnings"])


def test_snapshot_is_ok_when_everything_loaded(config, tmp_path):
    pipe = make_pipeline(config)
    status = _client(pipe, tmp_path).get("/api/v1/snapshot").json()["system_status"]
    assert status["ok"] is True and status["warnings"] == []
    assert status["modules"]["ml"] == {"enabled": False, "loaded": False, "error": None}   # off on purpose: no warning


# -- B-05: reset only from this server's own pages, with an explicit header ----------------------------------
def test_reset_needs_the_confirm_header(config, tmp_path):
    client = _client(make_pipeline(config), tmp_path)
    assert client.post("/api/reset").status_code == 403
    assert client.post("/api/reset", headers={"X-ARES-Confirm": "reset"}).status_code == 200


def test_reset_from_another_website_is_refused(config, tmp_path):
    client = _client(make_pipeline(config), tmp_path)
    headers = {"X-ARES-Confirm": "reset", "Origin": "https://evil.example"}
    assert client.post("/api/reset", headers=headers).status_code == 403
    same_site = {"X-ARES-Confirm": "reset", "Origin": "http://testserver"}
    assert client.post("/api/reset", headers=same_site).status_code == 200
