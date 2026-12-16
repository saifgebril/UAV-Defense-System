from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from ares_backend.app import create_app
from conftest import alert_event, feed_file, make_pipeline, telemetry_record, write_jsonl


@pytest.fixture
def client(config):
    pipe = make_pipeline(config)
    app = create_app(config, pipe, start_pipeline=False)
    with TestClient(app) as test_client:
        test_client.pipe = pipe  # type: ignore[attr-defined]
        yield test_client


def load(client, config, rows, alerts=()):
    write_jsonl(feed_file(config), rows)
    if alerts:
        write_jsonl(config.feed_dir / "alerts_a.jsonl", list(alerts))
    client.pipe.step()


def test_health_and_empty_state(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    body = client.get("/api/telemetry/latest").json()
    assert body == {"available": False, "age_s": None, "seq": 0, "data": None}
    assert client.get("/api/alerts").json() == {"count": 0, "active_count": 0, "alerts": []}
    assert client.get("/api/track").json()["count"] == 0
    assert client.get("/api/status").json()["running"] is False


def test_latest_telemetry_and_track(client, config) -> None:
    load(client, config, [telemetry_record(0, lat=-35.363), telemetry_record(1, lat=-35.362)])
    body = client.get("/api/telemetry/latest").json()
    assert body["available"] and body["data"]["lat"] == -35.362 and body["age_s"] >= 0
    assert client.get("/api/track?limit=1").json()["points"] == [[-35.362, 149.165]]


def test_alert_endpoints_and_filters(client, config) -> None:
    load(client, config, [telemetry_record(0), telemetry_record(1, groundspeed_fused=90.0)],
         alerts=[alert_event("MON-M2-001", "TRIGGERED", "M2_GPS_STALE", severity="CRITICAL", source="course_monitor"),
                 alert_event("MON-M2-001", "RESOLVED", "M2_GPS_STALE", severity="INFO", source="course_monitor")])
    everything = client.get("/api/alerts").json()
    assert everything["count"] == 2 and everything["active_count"] == 1
    assert [a["alert_id"] for a in client.get("/api/alerts?active=true").json()["alerts"]] == ["ALT-STUB"]
    assert [a["alert_id"] for a in client.get("/api/alerts?active=false").json()["alerts"]] == ["MON-M2-001"]
    assert client.get("/api/alerts?limit=1").json()["count"] == 1
    events = client.get("/api/events?since_seq=1").json()
    assert events["count"] == 2 and events["last_seq"] == 3
    assert client.get("/api/alerts?limit=0").status_code == 422


def test_mission_and_status(client, config) -> None:
    mission = client.get("/api/mission").json()
    assert mission["loaded"] and mission["waypoints"][1]["name"] == "WP1"
    load(client, config, [telemetry_record(0)])
    status = client.get("/api/status").json()
    assert status["records_total"] == 1 and status["vehicle_type"] == "plane"
    assert status["feed_file"].endswith("telemetry_feed_a.jsonl")


def test_reset_endpoint(client, config) -> None:
    load(client, config, [telemetry_record(0, groundspeed_fused=90.0)])
    assert client.get("/api/alerts").json()["count"] == 1
    assert client.post("/api/reset", headers={"X-ARES-Confirm": "reset"}).json() == {"status": "reset"}
    assert client.get("/api/alerts").json()["count"] == 0
    assert client.get("/api/telemetry/latest").json()["available"] is False


def test_cors_allows_only_a_configured_dashboard_origin(client, config) -> None:
    origin = "http://192.168.56.1:5173"
    assert "access-control-allow-origin" not in client.get("/api/status", headers={"Origin": origin}).headers
    cfg = replace(config, api=replace(config.api, cors_origins=(origin,)))
    with TestClient(create_app(cfg, make_pipeline(cfg), start_pipeline=False)) as configured:
        response = configured.get("/api/status", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin


def test_dashboard_page_is_served(client) -> None:
    page = client.get("/")
    assert page.status_code == 200 and "ARES monitor" in page.text and "/ws" in page.text


def test_websocket_snapshot_then_live_updates(client, config) -> None:
    load(client, config, [telemetry_record(0)])
    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["telemetry"]["available"] and snapshot["alerts"]["count"] == 0
        assert snapshot["mission"]["loaded"] and len(snapshot["track"]) == 1
        write_jsonl(feed_file(config), [telemetry_record(1, groundspeed_fused=90.0)], append=True)
        client.pipe.step()
        seen = {}
        for _ in range(6):
            message = ws.receive_json()
            seen[message["type"]] = message
            if {"telemetry", "alert"} <= set(seen):
                break
        assert seen["telemetry"]["data"]["relative_time_sec"] == 1
        alert = seen["alert"]
        assert alert["event"]["state"] == "TRIGGERED" and alert["episode"]["impact"] == "impact of R1_KINEMATIC"
        assert alert["active_count"] == 1
