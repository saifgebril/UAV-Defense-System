from __future__ import annotations

import json
import os
import time

import pytest

from ares_backend.config import ConfigError, build_config, load_config
from ares_backend.store import StateStore
from ares_backend.tail import JsonlTailer
from conftest import alert_event, telemetry_record, write_jsonl


# ------------------------------------------------------------------ tailer
def test_tailer_reads_new_lines_only_once(feed_dir) -> None:
    tailer = JsonlTailer(feed_dir, "telemetry_feed_*.jsonl")
    assert tailer.poll() == ([], False)  # nothing there yet
    path = feed_dir / "telemetry_feed_a.jsonl"
    write_jsonl(path, [telemetry_record(0), telemetry_record(1)])
    records, new_file = tailer.poll()
    assert [r["relative_time_sec"] for r in records] == [0, 1] and new_file
    assert tailer.poll() == ([], False)
    write_jsonl(path, [telemetry_record(2)], append=True)
    records, new_file = tailer.poll()
    assert [r["relative_time_sec"] for r in records] == [2] and not new_file


def test_tailer_waits_for_a_half_written_line(feed_dir) -> None:
    tailer = JsonlTailer(feed_dir, "telemetry_feed_*.jsonl")
    path = feed_dir / "telemetry_feed_a.jsonl"
    line = json.dumps(telemetry_record(0)) + "\n"
    path.write_text(line + line[:20])
    assert len(tailer.poll()[0]) == 1
    with open(path, "a") as handle:
        handle.write(line[20:])
    records, _ = tailer.poll()
    assert len(records) == 1 and tailer.bad_lines == 0


def test_tailer_skips_bad_lines_and_counts_them(feed_dir) -> None:
    path = feed_dir / "telemetry_feed_a.jsonl"
    path.write_text("not json\n[1,2]\n" + json.dumps(telemetry_record(0)) + "\n\n")
    tailer = JsonlTailer(feed_dir, "telemetry_feed_*.jsonl")
    records, _ = tailer.poll()
    assert len(records) == 1 and tailer.bad_lines == 2


def test_tailer_switches_to_a_newer_file_and_flags_it(feed_dir) -> None:
    first = feed_dir / "telemetry_feed_a.jsonl"
    write_jsonl(first, [telemetry_record(0)])
    tailer = JsonlTailer(feed_dir, "telemetry_feed_*.jsonl")
    tailer.poll()
    second = feed_dir / "telemetry_feed_b.jsonl"
    write_jsonl(second, [telemetry_record(5)])
    os.utime(second, (time.time() + 5, time.time() + 5))
    records, new_file = tailer.poll()
    assert new_file and records[0]["relative_time_sec"] == 5 and tailer.current == second


def test_tailer_rereads_a_truncated_file(feed_dir) -> None:
    path = feed_dir / "telemetry_feed_a.jsonl"
    write_jsonl(path, [telemetry_record(0), telemetry_record(1), telemetry_record(2)])
    tailer = JsonlTailer(feed_dir, "telemetry_feed_*.jsonl")
    tailer.poll()
    write_jsonl(path, [telemetry_record(9)])  # replaced by a shorter file
    records, _ = tailer.poll()
    assert [r["relative_time_sec"] for r in records] == [9]


def test_tailer_missing_directory_is_not_an_error(tmp_path) -> None:
    assert JsonlTailer(tmp_path / "nope", "*.jsonl").poll() == ([], False)


# ------------------------------------------------------------------ store
def test_store_keeps_one_episode_per_alert_id() -> None:
    store = StateStore()
    store.add_event(alert_event("A1", "TRIGGERED", severity="WARNING", t=10))
    store.add_event(alert_event("A1", "ACTIVE", severity="CRITICAL", t=13))
    store.add_event(alert_event("A1", "RESOLVED", severity="INFO", t=20))
    (episode,) = store.alerts()
    assert episode["event_count"] == 3 and episode["state"] == "RESOLVED" and episode["active"] is False
    assert episode["severity"] == "CRITICAL"  # highest severity is kept, not the INFO of the resolution
    assert episode["first_flight_time_s"] == 10 and episode["last_flight_time_s"] == 20
    assert "resolved_at" in episode and store.active_count() == 0


def test_store_orders_newest_first_and_filters_active() -> None:
    store = StateStore()
    store.add_event(alert_event("A1", "TRIGGERED", t=1))
    store.add_event(alert_event("A2", "TRIGGERED", t=2))
    store.add_event(alert_event("A1", "RESOLVED", t=3))
    assert [a["alert_id"] for a in store.alerts()] == ["A2", "A1"]
    assert [a["alert_id"] for a in store.alerts(active=True)] == ["A2"]
    assert [a["alert_id"] for a in store.alerts(active=False)] == ["A1"]
    assert [e["seq"] for e in store.events_since(1)] == [2, 3]


def test_store_track_skips_zero_position_and_reset_clears_everything() -> None:
    store = StateStore(max_track_points=3)
    store.set_telemetry(telemetry_record(0, lat=0.0, lon=0.0))
    for i in range(5):
        store.set_telemetry(telemetry_record(i, lat=-35.0 - i / 1e4))
    assert len(store.track()) == 3
    store.add_event(alert_event("A1", "TRIGGERED"))
    run = store.run_id
    store.reset()
    assert store.telemetry()[0] is None and store.alerts() == [] and store.track() == []
    assert store.run_id == run + 1


def test_store_telemetry_age(monkeypatch) -> None:
    now = [100.0]
    store = StateStore(clock=lambda: now[0])
    assert store.telemetry()[1] is None
    store.set_telemetry(telemetry_record(0))
    now[0] = 102.5
    assert store.telemetry()[1] == pytest.approx(2.5)


# ------------------------------------------------------------------ config
def test_config_defaults_and_relative_paths(tmp_path) -> None:
    (tmp_path / "configs").mkdir()
    cfg_file = tmp_path / "configs" / "b.yaml"
    cfg_file.write_text("feed_dir: ../logs\nmission_file: ../m.waypoints\napi:\n  port: 9000\n")
    cfg = load_config(cfg_file)
    assert cfg.feed_dir == (tmp_path / "logs").resolve()
    assert cfg.mission_file == (tmp_path / "m.waypoints").resolve()
    assert cfg.api.port == 9000 and cfg.api.host == "127.0.0.1" and cfg.detector.vehicle_type == "plane"


@pytest.mark.parametrize("data, message", [
    ({}, "feed_dir is required"),
    ({"feed_dir": "x", "oops": 1}, "unknown key"),
    ({"feed_dir": "x", "api": {"port": 0}}, "between 1 and 65535"),
    ({"feed_dir": "x", "api": {"cors_origins": "*"}}, "list of strings"),
    ({"feed_dir": "x", "pipeline": {"poll_interval_s": 0}}, "greater than"),
    ({"feed_dir": "x", "detector": {"enabled": "yes"}}, "true or false"),
])
def test_config_errors(tmp_path, data, message) -> None:
    with pytest.raises(ConfigError, match=message):
        build_config(data, tmp_path)


def test_config_missing_file(tmp_path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_shipped_backend_config_loads() -> None:
    from conftest import ROOT

    cfg = load_config(ROOT / "configs" / "backend.yaml")
    assert cfg.api.port == 8000 and cfg.detector.vehicle_type == "plane"
    assert cfg.mission_file.name == "demo_course.waypoints" and cfg.mission_file.is_file()
