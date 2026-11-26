# Demo pipeline: telemetry monitor, replay, feed and alerts

The course monitor is the **ground-side telemetry stage** of the first demo. It reads MAVLink (live or from a saved `.tlog`), checks the aircraft against the planned course, and writes machine-readable files that the other parts consume.

```
ArduPlane SITL (VM1) ──MAVLink/UDP──► course_monitor (VM2) ──files──► detector · mission impact · API · dashboard
        or a saved .tlog ──replay────►        │
                                              └─ map (HTML), CSV/JSONL log, telemetry feed, alerts
```

**ARES is read-only.** Nothing in this package sends a MAVLink message to the aircraft.

## 1. Run it

Install once (Python 3.10+):

```bash
cd simulation/test1Gather
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

**Replay a saved flight** (normal flight, GPS-jump flight, ...). The monitor uses the recorded time, so stale-GPS and link-loss logic behave as in the live flight:

```bash
.venv/bin/python -m course_monitor --config examples/monitor.vm.yaml \
    --course path/to/mission.waypoints --replay flight.tlog --speed 1 --no-open
# --speed 1 real time | --speed 5 five times faster | --speed max as fast as possible
```

`--replay` takes any timestamped MAVLink `.tlog` (MAVProxy / Mission Planner / QGC logs). It ends by itself when the file ends.

**Live, two VMs** (see the header of `examples/monitor.vm.yaml`):

```bash
# VM1 (simulation)
sim_vehicle.py -v ArduPlane --out udp:<VM2_IP>:14550 --out udp:<VM2_IP>:14552
# VM2 (ground system): the monitor listens on 14550, the MAVProxy GCS on 14552
.venv/bin/python -m course_monitor --config examples/monitor.vm.yaml
mavproxy.py --master udpin:0.0.0.0:14552
```

Only one program can bind a UDP port, which is why MAVProxy and the monitor get different outputs. Addresses live in the config file; going to three laptops means changing `<VM2_IP>`.

**No SITL at hand:** run the monitor with `examples/monitor.dev.yaml` (listens on 127.0.0.1:14561, system id 2) and send synthetic telemetry with `python tools/simulate_udp.py --scenario all --vehicle plane`.

Tests: `pytest` (or `pytest tests`), 140 tests, no network or SITL needed.

## 2. Course files

`course.file` accepts YAML/JSON (`name`, `waypoints: [{name, lat, lon}]`) **or** an ArduPilot/Mission Planner/QGC mission file (`.waypoints`, `.wp`, `.mission`, first line `QGC WPL 110`). For mission files only navigation commands that carry a position are used (16, 17, 18, 19, 20, 21, 22, 31, 82). Line `seq 0` is `HOME`, the others are `WP<seq>`, the same names the mission-impact code uses. A final RETURN_TO_LAUNCH has no position, so it is **not** part of the course; end the mission with a waypoint at home if the return leg should be monitored.

**Plane turns.** A fixed-wing aircraft cuts corners. A 90° turn of radius R misses the corner by about 0.29·R (23 m at the 80 m `WP_LOITER_RAD`, 41 m at R = 140 m), which exceeds a 30 m limit. `thresholds.corner_radius_m` / `thresholds.corner_allowance_m` raise the limit by the allowance while the aircraft is within the radius of a waypoint (default 0 = off; `monitor.vm.yaml` uses 150 m / 35 m). Far from corners the plain limit applies. These two numbers come from the geometry and ArduPlane's default parameters, **not** from a recorded mission flight; check them on the first real mission recording (`cross_track_m` is in the feed).

## 3. Output files

All in `telemetry.log_dir` (default `results/logs` next to the config file; `results/` is git-ignored).

| File | What |
|---|---|
| `telemetry_feed_<time>.jsonl` | **The feed.** One JSON record per new `GLOBAL_POSITION_INT` (about 4 per second). For the detector and the API. |
| `latest_telemetry.json` | The newest feed record, replaced atomically. For `GET /api/telemetry/latest`. |
| `alerts_<time>.jsonl` | The monitor's own alert events (rules `M1`..`M4`), one per line. |
| `latest_alerts.json` | The last `feed.alert_history` events as a JSON list. For `GET /api/alerts`. |
| `telemetry_<time>.csv` / `.jsonl` | The original per-position log the dashboard already reads. Existing columns are unchanged; columns were only **appended**. |
| map HTML | The Folium map (unchanged). |

### Feed record (`ares.telemetry/1`)

One flat object. Fields are `null` when unknown; the file is strict JSON (no `NaN`). Nothing is dropped for a poor GPS fix, so jamming is visible to the detector.

| Group | Fields |
|---|---|
| Time | `timestamp` (epoch s, from the message), `timestamp_utc`, `relative_time_sec` (since the first record), `time_boot_ms` (UAV time) |
| Vehicle | `vehicle_type` (`plane`/`copter`/`vtol`/`rover`...), `sysid`, `flight_mode`, `is_armed` (0/1), `armed` (bool) |
| Fused position (EKF) | `lat`, `lon`, `alt_msl`, `alt_relative`, `vx`, `vy`, `vz` (m/s), `heading`, `groundspeed_fused` |
| Raw GPS | `raw_lat`, `raw_lon`, `raw_alt`, `raw_vel`, `raw_cog`, `gps_fix_type`, `satellites_visible`, `eph`, `epv`, `raw_gps_age_s` |
| HUD | `airspeed`, `groundspeed_hud`, `climb_rate`, `throttle_pct` |
| Mission | `mission_seq` (`MISSION_CURRENT`), `nav_wp_dist_m`, `nav_xtrack_error_m` (ArduPilot's own, if sent) |
| Course monitor | `course_status` (`OK`/`STALE`/`INVALID_FIX`/`NO_DATA`), `cross_track_m`, `course_limit_m`, `course_alert_active` |
| Aliases for the dashboard/API | `alt` (= `alt_relative`), `groundspeed` (= `groundspeed_fused`), `satellites` (= `satellites_visible`) |

A record is written once every source it merges (autopilot heartbeat, `GPS_RAW_INT`, `VFR_HUD`) has been seen, so the first fraction of a second of a link is skipped. Heartbeats from ground stations (`MAV_TYPE_GCS`, sysid 255) are ignored: they do not describe the aircraft.

### Monitor alert events

Same shape as the detector's alerts (`alert_id`, `state` TRIGGERED/ACTIVE/RESOLVED, `rule_id`, `rule_name`, `severity`, `confidence`, `description`, `telemetry_context{flight_mode,is_armed,lat,lon,alt_rel_m,groundspeed_mps}`, `metrics{observed_value,baseline_threshold,unit,consecutive_violations}`, `mitigation_hint`) plus `"source": "course_monitor"`. `telemetry_context.lat/lon` is the last known position, so mission impact can place a link-loss alert.

| Rule | Raised when | Severity |
|---|---|---|
| `M1_COURSE_DEVIATION` | cross-track above the limit (hysteresis applies) | WARNING, CRITICAL above 2x the limit |
| `M2_GPS_STALE` | position older than `stale_after_s` | CRITICAL |
| `M3_GPS_INVALID_FIX` | fix below `min_fix_type` or unusable coordinates | WARNING, CRITICAL if fix < 2 |
| `M4_LINK_LOSS` | no MAVLink message at all for `link_loss_after_s` (3 s) | CRITICAL |

`ACTIVE` repeats every `alert_repeat_s` (30 s). The rule names and descriptions are worded so the mission-impact classifier recognises them (course / stale / invalid / heartbeat); keep that if you edit them. **The alert JSON format is not frozen yet**; if it changes, only `alerts.py` needs to follow.

## 4. For the other parts

- **Detector (Yassin):** `tools/check_feed_with_ares.py --feed <telemetry_feed.jsonl> --ares-src <ares_anomaly_detector/src>` feeds the records into `AnomalyDetector.process_frame` unchanged and optionally injects a raw-GPS jump (`--gps-jump 140 155`). On the recorded flight it gives 0 alerts clean, and R1/R5/R6 with a jump. Note that his offline CSV marks 333 of 854 airborne rows as disarmed (`Mode(0x00000000)`) because his reader lets the ground station's heartbeats overwrite the aircraft's mode and armed state; this feed does not have that problem.
- **API (Tamer):** serve `latest_telemetry.json` and `latest_alerts.json`, or tail the two `.jsonl` files. Merge the detector's alerts into the same list; both use the same shape.
- **Mission impact (Belal):** use the same mission file the monitor reads; waypoint names match (`HOME`, `WP<seq>`).
- **Recordings (Seif Emad):** deliver the `.tlog` and the `.waypoints` file of each flight. Replay it with `--replay`.
- **Dashboard (Ahmad):** the CSV/JSONL columns are unchanged; new columns were appended.

## 5. Known limits

- Cross-track is distance to the nearest leg of the polyline. The aircraft's progress along the mission is not tracked (`mission_seq` is in the feed).
- The corner allowance and the 30 m limit have not been checked on a real mission flight (the only recording on hand flies a circle, no mission).
- `ATTITUDE`, battery and IMU messages are not read; add them to `DEFAULT_MESSAGE_TYPES` and `feed.py` if a rule needs them.
- Live runs use the receiver's clock for `timestamp`; replays use the recorded one.
