# GPS Course Monitor: Implementation and Experiment Notes

## 1. Context

This feature adds read-only GPS course monitoring to the UAV Defense Ubuntu project. It is implemented as a standalone Python package under `simulation/test1Gather/` because the existing `start-defense` ground-station source was not available for a direct integration.

The monitor consumes ArduPilot MAVLink telemetry, compares the UAV position with a configured waypoint course, raises cross-track alerts, rejects invalid or stale GPS data, and continuously writes a Folium/Leaflet HTML map. It never sends MAVLink commands, mission items, parameter changes, mode changes, or arming requests.

The source reference was the attached console output from `start-defense`, which showed MAVLink telemetry over UDP and the ArduPilot SITL home position `-35.363262,149.165237`. No real vehicle, ArduPilot SITL instance, or production ground station was available locally.

## 2. Objective and Scope

Implemented:

- YAML/JSON configuration, including course definition and telemetry connection.
- MAVLink receive path for `HEARTBEAT`, `GPS_RAW_INT`, `GLOBAL_POSITION_INT`, and `VFR_HUD`.
- GPS status handling: `NO_DATA`, `INVALID_FIX`, `STALE`, and `OK`.
- Cross-track error relative to the nearest course leg.
- Alert activation, hysteresis-based clearing, and periodic repeat.
- Bounded traveled-track history, with a new track segment after any telemetry gap.
- Map and status panel with current position, route, current leg, track, cross-track offset, fix data, and last-known warning.
- Console logging and CLI.
- Synthetic MAVLink simulator for normal, deviation, stale, invalid, and combined scenarios.
- Unit and end-to-end verification.

Not implemented:

- Integration into the actual `start-defense` source tree or its UI.
- Mission upload or route following/control.
- Persistent storage, database, or historical replay.
- Multi-vehicle tracking.
- Hardware RTK/GPS validation.
- Offline map packaging.

## 3. Environment Used

- OS: Linux
- Python: 3.14.8
- Package root: `simulation/test1Gather/`
- Virtual environment: `simulation/test1Gather/.venv/`
- Runtime dependencies: `pymavlink>=2.4.50`, `folium>=0.20.0`, `PyYAML>=6.0`
- Test dependency: `pytest>=8.0`
- MAVLink dialect: `ardupilotmega`
- Development mode: `udpin:127.0.0.1:14561`, system ID `2`, sender `udpout:127.0.0.1:14561`
- SITL mode: `udpin:127.0.0.1:14551`, system ID `1`, SITL output `udp:127.0.0.1:14551`
- Legacy input: `udpin:0.0.0.0:14551`, system ID `1`
- Development map: `simulation/test1Gather/results/development/map/course_map.html`
- SITL map: `simulation/test1Gather/results/sitl/map/course_map.html`

Port `14551` is used for SITL mode to avoid colliding with the `start-defense` listener shown on UDP 14550. Development mode uses a separate port, `14561`, and a different system ID, so synthetic and SITL telemetry cannot be mistaken for each other. All endpoints are configurable.

## 4. Architecture

```text
MAVLink UDP stream
        |
        v
MavlinkSource (pymavlink recv_match)
        |
        v
parse_update() -> TelemetryUpdate
        |
        v
CourseMonitor.ingest()
  - validate coordinates
  - track fix quality and freshness
  - choose status
  - project position onto course
  - update alert state and track history
        |
        +--> logging (UTC)
        |
        +--> MapRenderer (Folium HTML)
```

File layout:

| Path | Purpose |
| --- | --- |
| `course_monitor/config.py` | Strict YAML/JSON loading and validation. |
| `course_monitor/models.py` | Course, telemetry, status, and view data models. |
| `course_monitor/geo.py` | Haversine distance, bearing, destination point, and route projection. |
| `course_monitor/telemetry.py` | MAVLink message-to-model conversion. |
| `course_monitor/sources.py` | Read-only pymavlink receive source. |
| `course_monitor/monitor.py` | Status state machine, alerts, track, logging, and main loop. |
| `course_monitor/render_map.py` | Folium map and status panel generation. |
| `course_monitor/cli.py` | Command-line interface. |
| `examples/monitor.yaml` | Legacy example valid configuration. |
| `examples/monitor.dev.yaml` | Development mode: port `14561`, system ID `2`, separated outputs. |
| `examples/monitor.sitl.yaml` | SITL mode: port `14551`, system ID `1`, separated outputs. |
| `examples/course.yaml` | Example SITL-area course. |
| `examples/start_monitor.py` | Standalone example using the example configuration. |
| `tools/simulate_udp.py` | Synthetic MAVLink UDP sender. |
| `tests/` | Unit, render, and state-machine tests. |

## 5. Course and Cross-Track Calculation

A course is a consecutive list of at least two waypoints. Every consecutive pair is a route leg. The route is not automatically closed; to create a loop, repeat the first waypoint as the final waypoint.

For each usable position, the monitor:

1. Converts the UAV and route points into a local east/north plane centered on the UAV.
2. Projects the UAV position onto every route leg.
3. Clamps the projection to each leg's endpoints.
4. Selects the leg with the smallest distance.
5. Reports that distance as the cross-track error and marks the leg as the nearest leg.

Haversine distance and initial bearing are used for geographic calculations. The local projection is appropriate for the short course distances in this project; it is not intended for continent-scale routes or polar navigation.

Cross-track error is computed only while the telemetry status is `OK`. If the position is stale or the fix is invalid, cross-track is reported as unavailable instead of using an old value.

## 6. Telemetry and Status Handling

### Message use

| Message | Fields used |
| --- | --- |
| `HEARTBEAT` | Vehicle mode and armed flag. |
| `GPS_RAW_INT` | Latitude, longitude, fix type, satellites, EPH/EPV, speed, COG. |
| `GLOBAL_POSITION_INT` | Latitude, longitude, relative altitude, ground speed from `vx`/`vy`. |
| `VFR_HUD` | Ground speed and altitude fallback. |

Messages are accepted only from the configured `system_id` (default `1`); set `system_id: null` to accept any source.

A position is rejected when coordinates are missing, non-finite, outside valid latitude/longitude bounds, or exactly `(0, 0)`. A fix is rejected when no `GPS_RAW_INT` has been received, the fix data is older than `stale_after_s`, or the fix type is below `min_fix_type` (default `3`, meaning 3D or better).

### Status precedence

The status is chosen in this order:

1. `NO_DATA` - no usable position and no recent invalid-coordinate message.
2. `INVALID_FIX` - no usable position but a recent invalid coordinate was received.
3. `STALE` - a position exists, but its age exceeds `stale_after_s`.
4. `INVALID_FIX` - invalid coordinates arrived within the stale window.
5. `INVALID_FIX` - fix quality is unknown, stale, or below the configured minimum.
6. `OK` - position is current and fix quality is acceptable.

Stale telemetry takes precedence over an invalid fix when the whole position is old. This ensures an outage is reported as an outage rather than only as a bad fix.

### Last-known position

`last_known` is updated only while the status is `OK`. It is therefore the last verified position, not merely the last received coordinate. When status is not `OK`, the current-position marker is removed from the map and the last-known marker is drawn in gray with an explicit "NOT current" warning and age.

## 7. Alerts

Cross-track alert behavior:

- Activate when cross-track error is greater than `thresholds.cross_track_m`.
- Clear when error is below `thresholds.cross_track_m - thresholds.hysteresis_m`.
- Repeat every `thresholds.alert_repeat_s` while still active.
- Clear immediately when telemetry is no longer current; the stale or invalid-fix alert then explains why.

Stale and invalid-fix alerts are independently controlled by `alert_on_stale` and `alert_on_invalid_fix`.

Alerts are written to the console log and shown on the map status panel. The map uses a red current marker while a cross-track alert is active.

At startup, if a position arrives before the first `GPS_RAW_INT`, the monitor briefly reports `INVALID_FIX` with "GPS fix quality unknown" until the first fix message arrives. This is intentional; no fix is assumed.

## 8. Track and Map

The traveled track stores points only while the status is `OK`. Points are spaced by at least `track.min_spacing_m` and the history is bounded by `track.max_points`.

If telemetry becomes stale or invalid, the next valid point starts a new track segment. The rendered track therefore does not draw a false straight line across a telemetry gap.

The map contains:

- Intended route and named waypoints.
- Nearest course leg.
- Traveled track, segmented at telemetry gaps.
- Current position when `OK`.
- Last-known position, gray and labeled "NOT CURRENT", when not `OK`.
- Cross-track offset from the current position to the nearest route point.
- Status panel with status, detail, cross-track error, threshold, fix type, satellites, EPH/EPV, speed, COG, mode, armed state, age, and last update.
- Legend and read-only notice.

The HTML page reloads at `map.refresh_s` so the browser picks up the latest rendered file. The map uses Folium and Leaflet from CDN links; internet access is required for the map library and tiles. With `tiles: null`, the tile background is blank, but the route, track, markers, and status panel still render if the Leaflet assets can be loaded.

## 9. Configuration

The configuration is strict: unknown keys are errors. Paths in the configuration are resolved relative to the configuration file, except the CLI `--map-output` override, which is resolved from the current directory.

Example (development mode):

```yaml
telemetry:
  connection: "udpin:127.0.0.1:14561"
  system_id: 2
  log_dir: "../results/development/logs"
  stale_after_s: 5.0
  min_fix_type: 3

course:
  file: "course.yaml"

thresholds:
  cross_track_m: 30.0
  hysteresis_m: 2.0
  alert_repeat_s: 30.0
  alert_on_stale: true
  alert_on_invalid_fix: true

track:
  max_points: 2000
  min_spacing_m: 0.5

map:
  output: "../results/development/map/course_map.html"
  refresh_s: 1.0
  auto_open: true
  tiles: "OpenStreetMap"
  zoom_start: 16

status:
  interval_s: 1.0
```

The two mode configurations differ only in the values that isolate them:

| Setting | `monitor.dev.yaml` | `monitor.sitl.yaml` |
| --- | --- | --- |
| `telemetry.connection` | `udpin:127.0.0.1:14561` | `udpin:127.0.0.1:14551` |
| `telemetry.system_id` | `2` | `1` |
| `telemetry.log_dir` | `../results/development/logs` | `../results/sitl/logs` |
| `map.output` | `../results/development/map/course_map.html` | `../results/sitl/map/course_map.html` |

`telemetry.log_dir` is optional. When present, it is resolved relative to the configuration file, like `map.output`. When absent, the monitor keeps the legacy current-directory-relative `results/logs` path, so existing configurations are unaffected. The map-state file is derived from `map.output`, so separate map outputs also separate state files.

A course file can be either a top-level list of waypoints or:

```yaml
name: "SITL demo course"
waypoints:
  - name: "HOME"
    lat: -35.363262
    lon: 149.165237
  - name: "NORTHWEST"
    lat: -35.362000
    lon: 149.164500
```

Consecutive duplicate waypoints are rejected. A course needs at least two waypoints.

## 10. Read-Only Guarantees and Failure Behavior

- `MavlinkSource` only calls `recv_match`; there are no `send` calls in the monitoring package.
- The simulator is a separate test tool and is the only component that transmits MAVLink messages.
- A malformed message is ignored rather than crashing the monitor.
- A receive error is logged and retried after one second.
- A map-rendering error is logged once and monitoring continues.
- A missing dependency or connection error exits with a nonzero status.
- Configuration errors exit with status `2`.
- Keyboard interruption in the foreground logs "Stopped by operator" and closes the source.

## 11. Verification

### Automated tests

Command:

```bash
cd simulation/test1Gather
.venv/bin/python -m pytest tests -q
```

Result: `88 passed`.

Syntax check:

```bash
.venv/bin/python -m compileall -q course_monitor tests tools examples
```

Result: passed.

The tests cover coordinate validation, route projection, course/config validation, MAVLink parsing, status transitions, stale and invalid fix handling, hysteresis, track spacing/bounding/segmentation, map output, system-ID filtering, mode configuration isolation (ports, system IDs, log/map paths), relative `log_dir` resolution, legacy behaviour when `log_dir` is absent, and synthetic sender defaults/overrides.

### End-to-end simulator runs

A synthetic sender transmitted real MAVLink packets over UDP to the monitor. Each run used a clean monitor process and terminated it with SIGTERM.

| Scenario | Observed result |
| --- | --- |
| `normal` | Position tracked as `OK`; no cross-track alert. |
| `deviation` | Alert at 45.0 m cross-track; cleared at 27.0 m with 2.0 m hysteresis. |
| `invalid` | `INVALID_FIX` with `NO_FIX`, satellites `0`; no current position shown. |
| `stale` after a valid period | `STALE`; last-known position shown with age and "NOT current". |
| `all` | Startup fix unknown resolved to `OK`; deviation alert and clear; stale after 5 s; invalid fix; recovery to `OK`; map contained two separate traveled-track segments. |

The final combined map was written to `simulation/test1Gather/results/course_map.html` and contained the route, track, status panel, and last-known handling. Map snapshots from each scenario were kept in `/tmp` during verification.

Foreground interrupt handling was also checked: SIGINT produced the "Stopped by operator" log and a clean shutdown. For background processes, use SIGTERM instead of SIGINT.

## 12. Limitations and Integration Notes

- This is not yet part of `start-defense`. To integrate it, either call `CourseMonitor.ingest()` from the existing MAVLink message handler or forward the relevant messages to a dedicated UDP port and run this monitor as a separate process.
- Running two UDP listeners on the same address and port is not possible. Use a separate port, a MAVLink router/forwarder, or in-process message ingestion.
- No hardware or real ArduPilot SITL run was available. The simulator uses realistic MAVLink messages but cannot validate autopilot timing, radio loss, or real GPS behavior.
- The map requires browser internet access for Leaflet and tiles. It is not a fully offline map.
- The browser page reloads on the configured interval, which resets zoom and pan. Increase `map.refresh_s` for a more stable inspection view.
- The local route projection is suitable for the short demo course. Longer routes should use a geodesic projection or a proper spatial library.
- The monitor does not record a persistent flight log; console output and the current HTML map are the available evidence.
- The synthetic course and simulator use the ArduPilot SITL home area for convenience; they are not a flight authorization or operational route.
