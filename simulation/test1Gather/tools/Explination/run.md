# Running the GPS Course Monitor

This guide covers the standalone GPS course monitor in `simulation/test1Gather/`. It is a read-only MAVLink listener: it displays course status on an HTML map and in the console, but it never sends commands to a vehicle.

## 1. Requirements

- Linux with Python 3.10 or newer. The verified environment used Python 3.14.8.
- Network access to install Python packages and to load the Folium/Leaflet map assets in a browser.
- A MAVLink telemetry source, or the included synthetic simulator.
- No ArduPilot SITL, real flight controller, or `start-defense` process is required for the simulator test.

## 2. Install

From the repository root:

```bash
cd simulation/test1Gather
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

For tests:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
```

The verified virtual environment already exists at `simulation/test1Gather/.venv`.

## 3. Quick Start with the Simulator

Use two terminals from `simulation/test1Gather/`.

Terminal 1, start the monitor:

```bash
.venv/bin/python -m course_monitor \
  --config examples/monitor.yaml \
  --no-open
```

The monitor listens on UDP `14551` and writes:

```text
simulation/test1Gather/results/course_map.html
```

Open that file in a browser. Remove `--no-open` to let the monitor open it automatically when the first map is rendered.

Terminal 2, send the complete simulated scenario:

```bash
.venv/bin/python tools/simulate_udp.py --scenario all
```

The combined scenario runs for about 37 seconds and exercises:

1. Normal tracking.
2. A 45 m lateral deviation.
3. Return to the route.
4. A 7 s telemetry outage.
5. Invalid GPS fix (`NO_FIX`).
6. Recovery to normal tracking.

Stop the monitor with `Ctrl+C` in the foreground. In the console you should see "Stopped by operator".

If the monitor is running in the background, stop it with SIGTERM, not SIGINT:

```bash
kill -TERM <monitor_pid>
```

Non-interactive background shells may ignore SIGINT, which can make a background process appear to hang.

## 4. Simulator Scenarios

The simulator sends real MAVLink packets over UDP and exits when the requested scenario finishes.

```bash
# Normal route following
.venv/bin/python tools/simulate_udp.py --scenario normal --duration 10

# Constant 45 m lateral deviation
.venv/bin/python tools/simulate_udp.py --scenario deviation --duration 10

# Heartbeats only, no position
.venv/bin/python tools/simulate_udp.py --scenario stale --duration 10

# GPS fix type 1 (NO_FIX), satellites 0
.venv/bin/python tools/simulate_udp.py --scenario invalid --duration 10

# Full sequence: normal, deviation, normal, stale, invalid, normal
.venv/bin/python tools/simulate_udp.py --scenario all
```

`--scenario stale` alone sends no prior position, so a fresh monitor reports `NO_DATA`, not `STALE`. To see the stale state with a last-known position, either use `--scenario all`, or send a normal scenario first and then a stale scenario while the same monitor is still running.

`--scenario invalid` alone also has no prior valid position, so the map shows `INVALID_FIX` without a last-known marker. Use `--scenario all` to see invalid telemetry after a valid position has been established.

Options:

```text
--target CONNECTION      default udpout:127.0.0.1:14551
--course PATH            default examples/course.yaml
--scenario NAME          all, normal, deviation, stale, or invalid
--duration SECONDS       default 10.0, for single-phase scenarios
--rate HZ                default 5.0
--speed MPS              default 8.0
--deviation-m METERS     default 45.0
--system-id ID           default 1
--component-id ID        default 1
```

## 5. Configuration

The example configuration is `examples/monitor.yaml`. Paths inside it are relative to that file, so `../results/course_map.html` resolves to `simulation/test1Gather/results/course_map.html`.

```yaml
telemetry:
  connection: "udpin:0.0.0.0:14551"
  system_id: 1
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
  output: "../results/course_map.html"
  refresh_s: 1.0
  auto_open: true
  tiles: "OpenStreetMap"
  zoom_start: 16

status:
  interval_s: 1.0
```

Configuration rules:

- YAML or JSON is accepted.
- Unknown keys are rejected.
- `course` must contain either `file` or inline `waypoints`, not both.
- A course needs at least two waypoints.
- Consecutive identical waypoints are rejected.
- Set `telemetry.system_id: null` to accept any MAVLink system ID.
- `min_fix_type: 3` means 3D or better.
- `map.tiles: null` disables the background tile layer.
- `map.output` is resolved relative to the configuration file.
- `map.refresh_s` controls how often the HTML file is regenerated and reloaded.

To close a route loop, repeat the first waypoint as the final waypoint. The monitor connects consecutive waypoints only; it does not automatically add a closing leg.

See `examples/course.yaml` for the demo course around the ArduPilot SITL home position.

## 6. Command-Line Options

```text
.venv/bin/python -m course_monitor --config CONFIG [options]
```

| Option | Meaning |
| --- | --- |
| `--config PATH` | Required YAML/JSON configuration file. |
| `--course PATH` | Override the course file from the configuration. Relative to the current directory. |
| `--connection STR` | Override `telemetry.connection`, for example `udpin:0.0.0.0:14560`. |
| `--map-output PATH` | Override `map.output`. Relative to the current directory. |
| `--no-open` | Do not open the map in a browser automatically. |
| `--log-level LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. Default `INFO`. |

The standalone example is equivalent to the CLI with the example configuration:

```bash
.venv/bin/python examples/start_monitor.py
```

It uses `examples/monitor.yaml`, including its `auto_open: true` setting. Set `BROWSER=true` in a headless environment to suppress a real browser launch if needed.

## 7. Connecting Real Telemetry

For a MAVLink UDP stream already arriving on the machine, set:

```yaml
telemetry:
  connection: "udpin:0.0.0.0:14551"
```

or override it:

```bash
.venv/bin/python -m course_monitor \
  --config examples/monitor.yaml \
  --connection "udpin:0.0.0.0:14560" \
  --no-open
```

Important:

- This is a read-only listener. Do not point it at a serial port that is already owned by another process.
- Two processes cannot normally bind the same UDP address and port. If `start-defense` already listens on `14550`, use `14551` or another free port.
- To consume the same stream as another ground station, configure a MAVLink router/forwarder, or integrate the monitor in-process by passing received messages to `CourseMonitor.ingest()`.
- The monitor filters to `HEARTBEAT`, `GPS_RAW_INT`, `GLOBAL_POSITION_INT`, and `VFR_HUD`.
- ArduPilot must publish GPS and position telemetry for the monitor to reach `OK`.

This standalone monitor has not been wired into the actual `start-defense` codebase or validated against real hardware.

## 8. Reading the Map

The map shows:

- Blue line: intended route.
- Blue markers: configured waypoints.
- Orange line: nearest course leg.
- Green line(s): traveled track. A new segment starts after a telemetry gap.
- Green marker: current position while status is `OK`.
- Gray marker: last verified position when status is not `OK`, labeled "NOT CURRENT".
- Dashed red line: cross-track offset to the route.
- Status panel: status, detail, cross-track error, threshold, fix type, satellites, EPH/EPV, speed, COG, mode, armed state, age, and last update.

Status meanings:

| Status | Meaning |
| --- | --- |
| `NO_DATA` | No usable GPS position has been received yet. |
| `INVALID_FIX` | GPS fix is unknown, stale, below the configured minimum, or coordinates are invalid. |
| `STALE` | The last position is older than `stale_after_s`. It is not current. |
| `OK` | Position is current and fix quality is acceptable. |

When status is not `OK`, the current-position marker and cross-track value are intentionally hidden. Only the gray last-known marker remains, with its age.

The HTML page reloads at `map.refresh_s`. This resets zoom and pan, so increase the interval if you need a stable view for inspection.

A browser needs internet access to load Folium's Leaflet assets and OpenStreetMap tiles. With `tiles: null`, the map background is blank but the route, track, markers, and panel still render when the Leaflet assets load.

## 9. Reading the Console Log

Log timestamps are UTC. Example lines:

```text
INFO Course monitor is READ-ONLY: no commands are sent to the UAV
INFO Course 'SITL demo course' with 6 waypoints; cross-track threshold 30.0 m; stale after 5.0 s; min fix 3D
WARNING ALERT: cross-track error 45.0 m exceeds threshold 30.0 m
INFO Cross-track alert cleared: 27.0 m is below 28.0 m
WARNING ALERT: UAV telemetry is stale (5.0 s); position is NOT current
WARNING ALERT: GPS fix is not usable: GPS fix NO_FIX is below required 3D or better
INFO Telemetry recovered: GPS position is current again
```

At startup, a position message can arrive before the first `GPS_RAW_INT`. That produces a brief "GPS fix quality unknown" `INVALID_FIX` alert until the first fix message arrives, normally within the same telemetry cycle.

Exit codes:

| Code | Meaning |
| --- | --- |
| `0` | Clean shutdown. |
| `1` | Connection, source, or unexpected runtime failure. |
| `2` | Configuration or course-file error. |

## 10. Expected Verification Results

With the verified environment:

- `pytest tests -q` reports `51 passed`.
- `python -m compileall -q course_monitor tests tools examples` passes.
- `normal` reaches and stays `OK` after the initial fix-quality transient, with no deviation alert.
- `deviation` alerts at 45.0 m and clears at 27.0 m, below the 28.0 m hysteresis threshold.
- `all` shows the deviation alert, stale outage after 5 s, `NO_FIX`, recovery, and two rendered track segments.
- The map contains the route, track, current or last-known position, cross-track offset, status panel, and read-only notice.

Run the automated tests with:

```bash
cd simulation/test1Gather
.venv/bin/python -m pytest tests -q
```

## 11. Troubleshooting

### `Address already in use`

Another process is already using UDP port 14551. Choose another port with `--connection` and update the simulator's `--target` to match, or stop the other listener. Do not reuse the `start-defense` port 14550 unless that process is stopped or forwarding.

### No status other than `NO_DATA`

- The simulator may not be running.
- The simulator's host/port or system ID may not match the monitor configuration.
- A firewall may be blocking UDP.
- The MAVLink stream may not include `GPS_RAW_INT` and `GLOBAL_POSITION_INT`.

Check the monitor connection and try the simulator with default settings:

```bash
.venv/bin/python tools/simulate_udp.py --scenario all --target udpout:127.0.0.1:14551
```

### `INVALID_FIX` with `NO_FIX`

The GPS fix type is below `min_fix_type`. Wait for a better fix, lower `min_fix_type` if 2D is acceptable, or check the autopilot/GPS configuration.

### `STALE` does not clear

The monitor has not received a fresh position within `stale_after_s`. Check the telemetry link and confirm that `GLOBAL_POSITION_INT` or `GPS_RAW_INT` is arriving. A heartbeat alone does not refresh the position.

### Map is blank

Open the HTML file directly from `simulation/test1Gather/results/`. If Leaflet or tiles do not load, check internet access. Try `tiles: null` to distinguish tile problems from missing map-library assets.

### Background process does not stop with Ctrl+C

Use `kill -TERM <pid>`. A background process started by a non-interactive shell may ignore SIGINT.

## 12. Limitations

- Standalone example only; not integrated with `start-defense`.
- No hardware or real SITL validation.
- No persistent flight log or database.
- No mission control or autopilot commands.
- Map assets require internet access.
- Route projection is local and suited to short courses.
- The browser refresh resets zoom and pan.
