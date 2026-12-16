from __future__ import annotations

import os
import time

import pytest

from ares_backend.pipeline import Pipeline
from conftest import StubDetector, StubImpact, alert_event, feed_file, make_pipeline, telemetry_record, write_jsonl


# ------------------------------------------------------------------ pipeline
def test_records_flow_to_the_store(config) -> None:
    pipe = make_pipeline(config)
    write_jsonl(feed_file(config), [telemetry_record(0), telemetry_record(1)])
    assert pipe.step() == 2
    record, _, seq = pipe.store.telemetry()
    assert record["relative_time_sec"] == 1 and seq == 2
    assert pipe.step() == 0


def test_detector_alert_gets_mission_impact_and_resolution_inherits_it(config) -> None:
    impact = StubImpact()
    pipe = make_pipeline(config, impact=impact)
    write_jsonl(feed_file(config), [telemetry_record(0), telemetry_record(1, groundspeed_fused=90.0)])
    pipe.step()
    (episode,) = pipe.store.alerts()
    assert episode["active"] and episode["impact"] == "impact of R1_KINEMATIC"
    assert episode["affected_waypoint"]["name"] == "WP1" and episode["source"] == "ares_detector"
    # the impact step is given the latest known position
    assert impact.calls[0][1] == {"lat": -35.363, "lon": 149.165}
    write_jsonl(feed_file(config), [telemetry_record(2, groundspeed_fused=20.0)], append=True)
    pipe.step()
    (episode,) = pipe.store.alerts()
    assert not episode["active"] and episode["impact"] == "impact of R1_KINEMATIC"
    assert len(impact.calls) == 1  # not recomputed for the resolution


def test_repeat_events_inherit_the_impact_of_the_first_event(config) -> None:
    impact = StubImpact()
    pipe = make_pipeline(config, impact=impact)
    write_jsonl(feed_file(config), [telemetry_record(0)])
    write_jsonl(config.feed_dir / "alerts_a.jsonl", [
        alert_event("MON-M1-001", "TRIGGERED", "M1_COURSE_DEVIATION", t=1),
        alert_event("MON-M1-001", "ACTIVE", "M1_COURSE_DEVIATION", t=31,
                    description="(Heartbeat) Aircraft is 50.0 m off the planned course."),
    ])
    pipe.step()
    assert len(impact.calls) == 1
    (episode,) = pipe.store.alerts()
    assert episode["event_count"] == 2 and episode["impact"] == "impact of M1_COURSE_DEVIATION"


def test_monitor_alerts_are_merged_with_their_source(config) -> None:
    pipe = make_pipeline(config)
    write_jsonl(feed_file(config), [telemetry_record(0)])
    write_jsonl(config.feed_dir / "alerts_a.jsonl", [
        alert_event("MON-M4-001", "TRIGGERED", "M4_LINK_LOSS", severity="CRITICAL", source="course_monitor")])
    pipe.step()
    (episode,) = pipe.store.alerts()
    assert episode["rule_id"] == "M4_LINK_LOSS" and episode["source"] == "course_monitor"
    assert episode["impact"] == "impact of M4_LINK_LOSS"


def test_a_new_feed_file_starts_a_fresh_run(config) -> None:
    detector = StubDetector()
    pipe = make_pipeline(config, detector=detector)
    first = feed_file(config)
    write_jsonl(first, [telemetry_record(0, groundspeed_fused=90.0)])
    pipe.step()
    assert pipe.store.alerts() and pipe.store.run_id == 1
    second = feed_file(config, "telemetry_feed_b.jsonl")
    write_jsonl(second, [telemetry_record(0)])
    os.utime(second, (time.time() + 5, time.time() + 5))
    pipe.step()
    assert pipe.store.alerts() == [] and pipe.store.run_id == 2 and detector.resets == 1
    assert pipe.store.telemetry()[0]["relative_time_sec"] == 0


def test_thread_survives_exceptions_and_reports_them(config) -> None:
    class Boom(StubDetector):
        def process(self, record):
            raise RuntimeError("boom")

    pipe = Pipeline(config, detector=Boom(), impact=StubImpact())
    write_jsonl(feed_file(config), [telemetry_record(0)])
    pipe.start()
    try:
        # Since branch 08 a failing record is rejected on its own (audit B-03) instead of aborting the
        # cycle; the error is reported under status()["ingest"] and as a snapshot warning.
        deadline = time.time() + 2
        while pipe.last_reject is None and time.time() < deadline:
            time.sleep(0.02)
        assert "boom" in (pipe.last_reject or "")
        assert pipe.status()["ingest"]["detector_errors"]["rules"] >= 1
        assert pipe.status()["running"] is True
    finally:
        pipe.stop()


def test_pipeline_works_without_detector_and_impact(config) -> None:
    from ares_backend.config import DetectorConfig, ImpactConfig
    from dataclasses import replace

    cfg = replace(config, detector=DetectorConfig(enabled=False), mission_impact=ImpactConfig(enabled=False))
    pipe = Pipeline(cfg)
    write_jsonl(feed_file(cfg), [telemetry_record(0)])
    write_jsonl(cfg.feed_dir / "alerts_a.jsonl", [alert_event("MON-M1-001", "TRIGGERED", "M1_COURSE_DEVIATION")])
    pipe.step()
    assert pipe.status()["detector"] == {"enabled": False} and pipe.store.alerts()[0]["alert_id"] == "MON-M1-001"
    assert "impact" not in pipe.store.alerts()[0]
