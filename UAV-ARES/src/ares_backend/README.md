# ARES backend: pipeline glue and API

The ground-side piece that connects the parts of the first demo. It reads what the course monitor writes, runs the anomaly detector on it, adds the mission impact, and serves everything to the dashboard over HTTP and WebSocket.

```
ArduPlane SITL ─MAVLink/UDP─► course monitor ──► telemetry_feed_*.jsonl ─┐
   or a saved .tlog (replay)   (simulation/test1Gather)  alerts_*.jsonl ─┤
                                                                          ▼
                                  ┌────────────────────────────  Pipeline (this package)
                                  │  1. detector      (Yassin: ares_anomaly_detector)
                                  │  2. mission impact (Belal: src/shared/mission_impact)
                                  │  3. state store (latest telemetry, track, alert episodes)
                                  ▼
                       FastAPI: /api/...  /ws  /   ──► dashboard (browser)
```

**Read-only.** Nothing here sends a command to the aircraft. The one state-changing endpoint, `POST /api/reset`, only clears the dashboard's memory.

## Run

Install (Python 3.10+): `pip install -r src/ares_backend/requirements.txt` (`uvicorn[standard]` is needed for the WebSocket).

**One-command demo on one machine** (replays a recording through the whole chain):

```bash
PYTHONPATH=src python -m ares_backend.demo --tlog flight.tlog --mission mission.waypoints --speed 1
# rehearse the GPS-jump flight before the real recording exists:
PYTHONPATH=src python -m ares_backend.demo --tlog flight.tlog --gps-jump 140 155
# then open http://localhost:8000/   (API docs: /docs)
```

`--gps-jump START END` shifts the *raw GPS* messages START..END seconds into the recording by ~134 m (`--jump-lat/--jump-lon` change it). The fused position is untouched, as in a spoofing attack, and the change goes through the real chain (monitor, feed, detector, impact). Without `--mission`, a course is derived from the recording itself (a stop-gap; use the real mission file when you have it).

**With the live monitor** (two VMs, or anything that writes the feed files):

```bash
# VM2: the monitor (see simulation/test1Gather/DEMO_PIPELINE.md and examples/monitor.vm.yaml)
python -m course_monitor --config examples/monitor.vm.yaml
# VM2: the backend; feed_dir must be the monitor's telemetry.log_dir
PYTHONPATH=src python -m ares_backend --config configs/backend.yaml
```

Command-line overrides: `--feed-dir --mission --detector-src --impact-src --host --port --no-detector`.

## Config (`configs/backend.yaml`)

| Key | Meaning |
|---|---|
| `feed_dir` | the folder the monitor writes to (`telemetry_feed_*.jsonl`, `alerts_*.jsonl`) |
| `mission_file` | the flown mission (`.waypoints` or course YAML); the same file the monitor uses |
| `detector.src_path` | folder with `detection.py` (default `ares_anomaly_detector/src`) |
| `detector.vehicle_type` | threshold profile `thresholds/<type>.yaml` |
| `mission_impact.src_path` | folder that contains the `mission_impact` package (default `src/shared`) |
| `api.host`, `api.port`, `api.cors_origins` | `0.0.0.0:8000`, any origin; change the address here, not in code |
| `pipeline.reset_on_new_run` | a new feed file (a new monitor run) clears the dashboard |

The detector and the mission-impact code are **imported from those folders, not copied**, so they stay in their authors' branches until the branches are merged. If one cannot be loaded the pipeline keeps running and `/api/status` says why. To try them from another checkout: `--detector-src <path>/ares_anomaly_detector/src --impact-src <path>/src/shared`.

## API

| Endpoint | Returns |
|---|---|
| `GET /` | a self-contained status page (works offline): aircraft, map of track and mission, alerts with impact |
| `GET /health` | `{"status": "ok"}` |
| `GET /api/status` | pipeline state: records read, feed file, telemetry age, detector and mission-impact status, last error |
| `GET /api/telemetry/latest` | `{"available": bool, "age_s": float\|null, "seq": int, "data": <feed record>\|null}`. `age_s` grows when the feed stops: use it for "connection lost". |
| `GET /api/alerts?active=&limit=` | alert **episodes**, newest first: `{"count", "active_count", "alerts": [...]}` |
| `GET /api/events?since_seq=&limit=` | the raw event stream (TRIGGERED/ACTIVE/RESOLVED), each with a `seq` |
| `GET /api/track?limit=` | `{"count", "points": [[lat, lon], ...]}` for the flown path |
| `GET /api/mission` | `{"loaded", "waypoints": [{index, name, lat, lon, alt_m}]}` |
| `POST /api/reset` | clears dashboard state for a new rehearsal; needs header `X-ARES-Confirm: reset` and refuses other websites' `Origin` (`curl -X POST -H 'X-ARES-Confirm: reset' http://127.0.0.1:8000/api/reset`) |
| `WS /ws` | first a `snapshot` (telemetry, alerts, mission, track, status), then `telemetry`, `alert` (`event` + its `episode`) and `status` (every 2 s) messages; a `snapshot` again after a reset or a new run |

An alert episode (one per `alert_id`) is the latest event plus bookkeeping (example values):

```json
{
  "alert_id": "ALT-D2C01941", "rule_id": "R1_KINEMATIC", "rule_name": "GPS_Kinematic_Implied_Velocity",
  "source": "ares_detector", "severity": "CRITICAL", "state": "TRIGGERED", "active": true,
  "first_triggered_at": 1795629627.89, "first_flight_time_s": 139.17, "last_flight_time_s": 142.2,
  "description": "Implied GPS velocity 80.1 m/s exceeds limit (moved 20.0m in 0.25s).",
  "telemetry_context": {"flight_mode": "CIRCLE", "is_armed": 1, "lat": -35.3601, "lon": 149.1677, "alt_rel_m": 59.2, "groundspeed_mps": 22.7},
  "metrics": {"observed_value": 80.1, "baseline_threshold": 55.0, "unit": "m/s", "consecutive_violations": 2},
  "affected_waypoint": {"index": 6, "name": "WP6", "lat": -35.36, "lon": 149.17, "distance_m": 33.4, "next": {"index": 7, "name": "WP7"}},
  "impact": "Possible deviation near WP6 (SOUTHEAST): position may be spoofed, route to next waypoint unreliable.",
  "event_count": 3
}
```

`source` is `ares_detector` or `course_monitor`. Both use the detector's alert shape. The alert and telemetry JSON are **not frozen**; the field names here are the ones the parts use today.

## How it works

- `tail.py` follows the newest feed and alert files (complete lines only, handles a switch to a newer file, truncation and bad lines).
- `adapters.py` loads the detector and the mission-impact code; the detector gets each feed record, mission impact gets each alert.
- `pipeline.py` runs one cycle per poll: new records → store → detector → alerts; the monitor's own alerts join the same stream. A new feed file starts a fresh run.
- **The impact is worked out once per alert, when it first appears.** Repeat events and the resolution inherit it. (The detector's repeat texts start with "(Heartbeat)", which the impact classifier reads as link loss; computing it once avoids that.)
- Alert types are given to the impact classifier through a rule-id table (`RULE_TYPE_HINT` in `adapters.py`), because the detector's descriptions do not always contain the words it looks for. Rules without an entry (R2, R4, R7) get the generic impact text.

## Tests

`pytest tests/ares_backend` (34 tests, no network, no SITL). Five more run the **real** detector and mission-impact code and are skipped unless both are found: set `ARES_DETECTOR_SRC` (folder with `detection.py`) and `MISSION_IMPACT_SRC` (folder containing `mission_impact/`), or merge the branches so the default locations exist.

## Checked

- Replay of the recorded 325 s flight through monitor → feed → detector → impact → API: clean flight = 0 alerts; with a raw-GPS jump at 140–155 s = R1, R5 and R6 alerts, each with a waypoint and an impact sentence.
- A real uvicorn server and a WebSocket client: snapshot, live telemetry (~4/s) and the alert arrive while the replay runs.

## Limits and open items

- The dashboard page here is a fallback. The team's dashboard (Ahmad) is not in the repo yet; it should use the same endpoints.
- The detector's R2, R4 and R7 alerts get the generic impact sentence; R7 needs roll/pitch, which the feed does not carry yet.
- State is in memory: restarting the backend re-reads the newest feed file from the start.
- No authentication; it is meant for a closed demo network. Do not expose it publicly.
- Tested with the detector at `willix_7` `90e4f43` and mission impact at `Belal-Ashraf` `ec83508`.
