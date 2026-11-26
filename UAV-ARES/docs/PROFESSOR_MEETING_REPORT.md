# UAV-ARES: Professor Meeting Report

Prepared 2026-11-27. Project: UAV-ARES (ARES Disruptor), AI-Assisted Cyber Defense and Response Platform for UAV Systems, AAST Project I.
Every number in this report comes from a test or replay that was actually run on 2026-11-27 (the integration work and the audit that followed it), except figures marked "documented", which are the teammates' own published results and were not re-measured by us.
The technical companion with exact files, bugs and reproduction steps is `docs/FULL_CODE_AUDIT.md`.

**Read this first (honest status):** the system works end to end **on replayed data**: recorded or simulated telemetry goes in, the detector and mission-impact modules raise
incidents, and the dashboard shows them and records operator actions. It has **not** yet been connected to the ArduPilot simulator and has **not** been tested on a real aircraft.
Parts of the dashboard still show fixed demo content (section 7), and a few real defects are listed in section 9.

---

## 1. Project overview

**What it is.** UAV-ARES is a ground-side monitor for one fixed-wing drone (ArduPlane). It listens to the drone's telemetry (position, speed, GPS quality, mode), looks for
signs that the data has been manipulated or degraded, turns each finding into an explained alert, relates it to the drone's mission, and shows it to a human operator.

**The problem.** GPS spoofing, GPS jamming and manipulated sensor readings change the telemetry in ways that are hard to see on a map and easy to confuse with ordinary sensor faults.
Existing ground stations (for example MAVProxy) show the data but do not detect, grade and explain security anomalies, or connect them to the mission.

**Objectives (from the SRS).** (1) detect GPS-based and flight-state anomalies from telemetry in near real time; (2) present each as a graded, explained alert with evidence;
(3) relate each alert to the mission (which waypoint, what consequence); (4) show telemetry, alerts and impact on a web dashboard; (5) evaluate detection quality with repeatable scenarios.

**Current scope.** One fixed-wing aircraft (ArduPlane) in simulation or replay, rule-based detection, a browser dashboard, operator acknowledgements recorded in an audit log.

**What it is not.**
- It does **not** control the aircraft. It is read-only by design: a search of all runtime code (monitor, backend, launcher, detector, mission impact) found no MAVLink send or command call.
  The only sender in the project is `tools/simulate_udp.py`, a test tool that sends synthetic telemetry to the monitor.
- It is not a ground control station (MAVProxy stays the GCS), not a flight-safety system, and not validated for real flight.
- It is not "AI" in the detection path today. The detection is rule-based with calibrated thresholds; the SRS lists an AI layer as an optional later extension.

---

## 2. System architecture

```mermaid
flowchart LR
    SRC["ArduPlane SITL<br/>or recorded .tlog"] -->|MAVLink over UDP| MON["Course monitor<br/>src/course_monitor<br/>rules M1-M4"]
    MON -->|"JSON Lines files<br/>telemetry + alerts"| PIPE["Backend pipeline<br/>src/ares_backend"]
    PIPE -->|"each telemetry record"| DET["Anomaly detector R1-R7<br/>vendor/ares_anomaly_detector<br/>(Yassin)"]
    DET -->|alerts| PIPE
    PIPE -->|"each new alert"| IMP["Mission impact<br/>vendor/mission_impact<br/>(Belal)"]
    IMP -->|"waypoint + sentence"| PIPE
    PIPE --> STORE[("State store<br/>in memory")]
    STORE --> ADAPT["GUI adapter<br/>gui_api.py<br/>incidents + risk score"]
    ADAPT -->|"HTTP /api/v1/snapshot<br/>polled every second"| GUI["Operator dashboard<br/>gui/"]
    GUI -->|"acknowledge / decision"| ADAPT
    ADAPT --> LOG[("Audit log<br/>operator_actions.jsonl")]
```

### Data flow, step by step

| Step | What happens | Where |
|---|---|---|
| 1 | MAVLink telemetry arrives over UDP (live) or from a `.tlog` file (replay) | `src/course_monitor/sources.py` |
| 2 | **Normalization:** several message types are merged into one flat record per position update. Unknown values (for example "255 satellites") become null | `src/course_monitor/feed.py` |
| 3 | The monitor applies its own four rules (course deviation, stale GPS, invalid fix, link loss) and writes alert events | `src/course_monitor/monitor.py`, `alerts.py` |
| 4 | Records and alerts are written to two files in a folder. That folder is the only link between monitor and backend | `results/.../logs/*.jsonl` |
| 5 | The backend tails those files. Every record is passed to Yassin's detector, which returns alerts for rules R1 to R7 | `src/ares_backend/pipeline.py`, `adapters.py` |
| 6 | Every new alert (monitor or detector) is passed to Belal's module, which adds the nearest waypoint and a plain-language impact sentence | `adapters.py` |
| 7 | Events are stored; the GUI adapter groups them into **incidents** (one per rule), computes a risk score and builds the dashboard's data | `store.py`, `gui_api.py` |
| 8 | The dashboard asks for a snapshot every second and redraws when something changed | `gui/src/dashboard/app.js` |
| 9 | The operator acknowledges a warning or records a decision on the recommendation; the backend appends it to the audit log | `gui_api.py`, `operator_actions.jsonl` |

Design choices worth explaining: the monitor and the backend are separate programs that only share files, so either can be restarted without the other; the teammates' detector and impact code are
**copied in unchanged** (`vendor/`, with checksums) so each person's work stays theirs.

---

## 3. Implemented functionality

| Feature | What it does | Why | Where | How tested | Current limits |
|---|---|---|---|---|---|
| Telemetry ingestion and replay | Reads MAVLink (live UDP or `.tlog`), normalises it | feed everything else with one clean format | `course_monitor/sources.py`, `feed.py` | 145 monitor tests (replay, telemetry, feed) | live path not tested against the simulator; no roll, pitch or barometer in the feed |
| Course monitor rules M1-M4 | course deviation, stale GPS, invalid fix, link loss, each with a lifecycle (TRIGGERED, ACTIVE, RESOLVED) | basic integrity checks that need no detector | `monitor.py`, `alerts.py` | monitor tests; replay with a 10 s telemetry gap: link loss at 43.25 s, stale GPS at 45.25 s, both resolved at 50.0 s | one aircraft; plane-turn allowance only checked geometrically |
| Anomaly detection R1-R7 | detects GPS jumps, drift, GPS health, GPS/EKF divergence, speed mismatch, vertical and attitude anomalies | the core security function | `vendor/ares_anomaly_detector` | 16 original tests; Yassin's four recordings through the full pipeline | see section 4 |
| Mission impact | names the nearest waypoint and writes a one-sentence consequence | an operator needs "what does this mean for the mission" | `vendor/mission_impact` | 15 original tests; shown in real replays | keyword based; generic sentence for R2, R4, R7 |
| Backend pipeline and API | ties the pieces together, keeps state, serves HTTP | one place that produces incidents | `src/ares_backend/` | 75 backend tests | in-memory state; no login |
| Incident management and risk score | groups alerts into incidents, computes an experimental risk score | one row per problem for the operator | `gui_api.py` | adapter and integration tests | see section 6 |
| Operator actions and audit log | acknowledge a warning, approve or reject the recommendation, record who and when | accountability; nothing is sent to the aircraft | `gui_api.py` | automated tests, a restart test, and a real browser click test | operator id is not authenticated |
| Dashboard | map, flight status, incidents, evidence, impact, operator buttons | the operator's view | `gui/` | 22 Node tests (state logic) plus screenshots and a click test | placeholder content in some panels |
| One-command launcher and test runner | `main.py` starts everything; `run_tests.py` runs every suite | easy to demonstrate and to verify | `main.py`, `run_tests.py` | runner verified to fail when a suite fails | |

---

## 4. Anomaly detection

Two separate components detect things; they are not the same engine.

- **Course monitor rules M1-M4** (always on): M1 course deviation (more than 30 m off the planned route), M2 GPS position stale (older than 5 s), M3 invalid GPS fix, M4 telemetry link loss (no message for 3 s).
- **Yassin's detector R1-R7** (loaded from `vendor/`): works on each telemetry record using thresholds calibrated on one recorded normal flight (`thresholds/plane.yaml`).
  It ignores the first 10 s of a flight, needs the aircraft armed, and for the aerodynamic rules also at least 5 m above ground.
  A rule must be violated for several consecutive samples ("persistence") before it alerts, and be normal for several before it clears.

| Rule | In plain terms | Needs these inputs | Warning / Critical | Status on current data |
|---|---|---|---|---|
| **R1 Kinematic** | Does the GPS position jump faster than the aircraft can fly? Computes the speed implied by two consecutive raw GPS positions | raw GPS lat/lon, time | 48 m/s / 55 m/s (critical triggers at once) | **Works.** Detected the step jump in Yassin's attack flight (critical) |
| **R2 Speed delta** | Do airspeed and groundspeed disagree too much? (Pitot or wind-sensor problem, or spoofed ground speed) | airspeed, groundspeed | 8 m/s / 14 m/s | Implemented and unit-tested; did not fire in any recorded scenario; impact sentence is generic |
| **R3 GPS health** | Is the GPS signal degrading (low fix type, few satellites, poor accuracy)? Typical of jamming | fix type, satellites, EPH | fix below 3, satellites below 6 or EPH above 3.0 m / satellites 3 or fewer, or no fix | **Works.** Detected the degradation scenario. Caveat: unknown values are treated as healthy |
| **R4 Vertical** | Is the aircraft climbing or descending too fast, or do GPS altitude and barometric altitude disagree? | relative altitude, GPS altitude, barometric altitude | 12 m/s climb / 25 m disagreement | **Partial.** There is no barometer field, so it compares GPS altitude with the EKF altitude (a proxy) |
| **R5 GPS vs EKF** | Does the raw GPS position disagree with the autopilot's fused position? Spoofing shifts the GPS but not the inertial estimate | raw and fused lat/lon | 25 m / 35 m | **Works.** Detected the step jump |
| **R6 Drift** | Over a 5 s window, does the distance the GPS says the aircraft moved match its own groundspeed? Catches slow spoofing | raw GPS lat/lon, groundspeed | 4.5 m/s / 7 m/s | **Works** on the drift scenario (documented time to detect: 10.74 s). Known gaps: slower drift is missed, and it can be attenuated when circling |
| **R7 Attitude** | Are roll or pitch beyond safe limits? | roll, pitch | roll 65 / 75 degrees, pitch 45 / 60 degrees | **Does not work on live monitor data:** the live feed has no roll or pitch (the detector would read them as 0). The backend reports this. It works on Yassin's recorded data, which includes roll and pitch |

Results on Yassin's recordings when run through our pipeline: normal flight, no incidents; step jump, R1 + R5 + R6; slow drift, R6; GPS degradation, R3.
Limits of that evidence: one normal flight plus three attacks that were *injected by software into recorded data*. False-alarm behaviour on other flights, and detection of real attacks, are unknown.

**Known detector-related risks** (details in the audit): a GPS dropout can be reported as "spoofing" because the detector does not look at how old the raw GPS is;
one GPS problem can create two incidents (R3 from the detector and M3 from the monitor); unknown GPS health is treated as healthy.

---

## 5. Mission-impact assessment

**Purpose:** turn "an alert happened at this position" into "what it means for the mission".

**How it works.** For each new alert the backend gives Belal's module the alert's rule name and text, its position, and the list of mission waypoints (from the mission file).
The module (1) finds the nearest waypoint and the leg of the route the aircraft is on, (2) classifies the alert by keywords in its text (GPS jump, EKF divergence, GPS lost, invalid fix, link loss, course deviation, or unknown),
(3) fills in a sentence template. The backend adds a keyword hint per rule id (for example R1 becomes "gps jump") so the right sentence is chosen. The result is shown on the incident.

**Examples from actual replays** (real flight data, mission `examples/demo_course.waypoints`):

| Alert | Sentence the dashboard showed |
|---|---|
| R1 GPS jump | "Possible deviation near WP3 (NORTH): position may be spoofed, route to next waypoint unreliable." |
| R5 GPS/EKF divergence | "Navigation solution disagrees with GPS near WP3; mission tracking unreliable." |
| M4 link loss (gap replay) | "Telemetry link lost after HOME; remaining mission cannot be monitored." |
| M2 stale GPS (gap replay) | "GPS data lost near HOME; aircraft position unknown, waypoint progress cannot be confirmed." |
| R4 vertical (any rule without a hint) | "Alert may affect the mission near HOME; check the aircraft state." (generic fallback) |

**Limits:** R2, R4 and R7 only get the generic sentence; slow drift (R6) gets the "may be spoofed" jump sentence; the link-loss sentence says "after" a waypoint but the module only knows the *nearest* one;
an alert at exactly position (0, 0) is treated as a real place. It does not estimate time or distance to anything, and it does not recommend an action beyond "review".

---

## 6. Backend and incident management

**Pipeline.** `Pipeline.step()` runs every 0.2 s: read new lines from the two files, store telemetry, run the detector, attach mission impact to each new alert, store the events.
If the detector or mission impact cannot be loaded, the backend keeps running without them and says so in `/api/status` (but see section 9).

**Alerts and incidents.** An *alert* has a life cycle: TRIGGERED, then ACTIVE (repeated every 3 s for the detector, 30 s for the monitor), then RESOLVED.
The dashboard works with *incidents*: all events of one rule are grouped into one incident, whose severity is the highest seen. Status is OPEN, ACKNOWLEDGED or RESOLVED.

**Severity.** INFO, WARNING, CRITICAL. A CRITICAL incident cannot be acknowledged or silenced (enforced in both the dashboard and the backend). Resolved incidents accept no action.

**Risk score (experimental).** `R = 0.30 A + 0.30 C + 0.25 S + 0.15 P`, the dashboard's own formula, re-implemented in Python and checked to give identical results on 30 input combinations.
A = highest *active* severity (0.1, 0.5 or 1.0), C = link factor, S = fraction of failing consistency checks (**always 0 here**, the backend does not produce it), P = how long the condition has lasted (capped at 30 s).
Levels: below 0.25 LOW, 0.25 MEDIUM, 0.50 HIGH, 0.75 CRITICAL. A critical alert is floored at HIGH. It is labelled experimental and "not a probability of attack". Resolved incidents drop to the lowest values.

**Evidence.** Each incident carries the measured value, the threshold, the unit, the rule, the member events and the vehicle state when it triggered.

**API.** `GET /api/v1/snapshot` (incidents, vehicle state, map data), `POST /api/v1/incidents/{id}/acknowledge`, `POST /api/v1/incidents/{id}/recommendation/decision`,
plus status and health endpoints. By default the server listens on this computer only. There is no login.

**Audit trail.** Each acknowledgement and decision is appended to `results/ops/operator_actions.jsonl` with the incident id, the operator id the dashboard sent, the decision and a server timestamp.
After a restart the same incident ids and acknowledgements come back. **Limits:** the operator id is a fixed placeholder (`operator_alpha`) and the file is plain text, so it is not tamper-proof.
These records are advice for people; **nothing is ever sent to the aircraft.**

---

## 7. Dashboard

| Section | What it shows | Real backend data? |
|---|---|---|
| Top bar | connection badge, link state and heartbeat age, clock | partly: the "LIVE TELEMETRY" badge means "the backend answered", not "data is fresh" |
| Summary cards | active UAVs, critical alerts, warnings, total events | counts are real; the **small trend lines are fixed demo shapes**; "Reporting 1/1" follows the vehicle state |
| Airspace Overview (map) | the aircraft, its flown track, the planned route, the location of the active anomaly | **real** (position, track, route, anomaly location). The legend lists a geofence that the backend does not provide |
| Recent Activity | the latest events | real |
| Incidents Queue | one row per incident: time, severity, type, description, status, buttons | real |
| Incident Details (right panel) | title, impact sentence, time and position, vehicle state at trigger, evidence (observed value and threshold), grouped events, risk score, Acknowledge and Approve/Reject buttons | real. **Exception:** the "Photo Record" tab shows a simulated camera graphic (not related to the incident) |
| UAVs page | flight instruments and kinematics | mostly real; "1/1 vehicles", "ArduPlane SITL" and "UDP 14550" are fixed text; battery is unavailable (shown as `--`) |
| Analytics page | the risk formula and the selected incident's components | real for a selected incident; with none selected it shows an **invented default score** |
| Defense page | a table "R01-R16 deterministic rules, all Active" and cards about an onboard arbiter | **not real. This describes a design specification, not UAV-ARES.** Do not present it as the system's rule set |
| Alerts page | not inspected in detail (a sidebar badge shows the open-alert count) | not checked |
| Settings page | display preferences | not inspected in detail |

How it talks to the backend: it asks `GET /api/v1/snapshot` once a second and redraws only if the data changed. If the backend becomes unreachable it keeps the last data on screen and shows DISCONNECTED.
When the operator clicks Acknowledge or Approve, the screen updates at once and the same action is sent to the backend, which becomes the source of truth on the next poll.
Verified in a real browser: clicking Acknowledge turned a warning to ACKNOWLEDGED, clicking Approve recorded `APPROVED`, and both appeared in the audit log.

---

## 8. Testing and verification

Latest run (2026-11-27, clean state), single command `python run_tests.py`; it returns a non-zero exit code if any suite fails (verified by substituting a failing suite):

| Suite | Tests | Result | What it proves | What it does not prove |
|---|---|---|---|---|
| Detector, original tests (vendored copy) | 16 | pass | Yassin's code behaves as his tests expect, including zero false alarms on his normal flight and detection of his three attacks | accuracy on other flights or real attacks |
| Mission impact, original tests | 15 | pass | Belal's code produces its sentences and never raises | whether the sentences are right for every alert type |
| Backend suite | 75 | pass | adapters, pipeline, tailing, store, config, API, GUI adapter, risk formula, operator actions, restart persistence, and the real detector plus real impact through the pipeline on Yassin's four recordings | behaviour with a live simulator, long runs, or hostile input |
| Course monitor | 145 | pass | telemetry parsing, replay, geometry, monitor rules, map output | live behaviour with ArduPilot |
| Dashboard (Node) | 22 | pass | dashboard state logic: grouping, acknowledge refusal for critical incidents, snapshot refresh, operator-action hook, outage handling | that the pages *look* right (there is no automated browser test) |
| Vendored files unchanged | 31 files | pass | the teammates' code is byte-identical to the commits `90e4f43` and `ec83508` | |
| **Total** | **273 tests plus the checksum check** | | | |

Breakdown by kind (my classification): **unit tests** are most of the monitor suite, both vendored suites and the Node suites; **integration tests** are the 15 detector-integration tests and the 5 real-module tests
(real code, real recordings, full backend); **API tests** use an in-process test client; **replay scenarios** were run as separate checks; **UI** coverage is the Node state tests, headless screenshots and one scripted browser click test.

Replay scenarios run (default configuration, real detector and mission impact loaded):

| Scenario | Data | Outcome |
|---|---|---|
| Normal flight | Yassin's real data | no incidents |
| GPS step jump | Yassin's real data | R1, R5, R6 critical, with impact text |
| Slow GPS drift | Yassin's real data | R6 |
| GPS degradation | Yassin's real data | R3 |
| Link loss and recovery | synthetic recording with a 10 s gap, real monitor | M4 and M2 raised, both resolved when telemetry returned |
| Degraded GPS fix | synthetic recording | R3 and M3 both raised (the known duplicate) |
| Operator workflow | live-paced replay, real browser | acknowledge and approve recorded and persisted |

Be careful with the synthetic recordings (they were built for testing, not realism): with the detector on they also raise R4 (their GPS and fused altitudes are inconsistent by construction) and, when they contain a position step, R1.
**For the meeting use Yassin's real recordings for detection demos.**

---

## 9. Known bugs and limitations

Full list with files and fixes: `docs/FULL_CODE_AUDIT.md`. No critical defect was found in the paths tested.

**Most important (High):**
1. **A failed detector load is invisible to the operator.** The console says "detector: enabled" and the dashboard looks normal even when the detector did not load. Only `/api/status` shows it. (We verified the detector does load by default.)
2. **The Defense page is not real.** It lists R01-R16 as "Active" and mentions an onboard arbiter, none of which exists here, and its rule numbers clash with the detector's R1-R7.

**Medium:** a GPS dropout can be labelled as spoofing (R5/R6 on stale GPS); unknown GPS health counts as healthy (R3 stays silent); one malformed event can lose later alerts or break the dashboard API;
very long incidents lose their start; the reset endpoint can be triggered from another website; operator identity is fixed and the audit log is not tamper-proof; impact sentences are generic for R2, R4, R7;
several fixed demo values on the dashboard (trend lines, Analytics default, UAVs text, photo panel).

**Design limitations:** R7 cannot work on live monitor data; R4 uses a proxy; M3 and R3 overlap; the risk score is experimental; there is no login; state is in memory; only one real normal flight exists for calibration.

---

## 10. Current project status

| Category | Items |
|---|---|
| **Completed and verified** | Telemetry replay and monitor rules (145 tests, replay scenarios). Real detector and mission impact integrated unchanged, checksum-verified, loaded by default. Backend pipeline and API. Incident grouping, evidence, experimental risk score. Operator acknowledgement and decisions with audit log and restart persistence (automated tests plus a real-browser click test). Dashboard displaying real incidents, evidence, impact, map. One-command launcher and test runner |
| **Implemented but partially verified** | Live UDP monitor path (code and tests, never run against the simulator). Dashboard pages other than Overview (read from source, not exercised). Timestamp correction in live mode (reasoned, not run live). Two-VM deployment (config written, not tested). Detector accuracy (one real flight plus injected attacks) |
| **In progress** | Preparing the controlled network and SITL connection: blocked because Windows could not reach either VM (the VMware host-only adapter was missing). No code changes are under way; the audit's fix list is not started |
| **Not implemented** | Connection to ArduPilot SITL. Roll, pitch and barometer in the live feed (so R7 and a true R4). Operator login and tamper-evident audit. Replacing dashboard placeholders. Impact sentences for R2, R4, R7. Recommended actions beyond "review". The AI-assisted layer. Real-aircraft testing |

SRS success criteria S1-S5 are met on replay data; S6 (dashboard shows live telemetry and alerts) is met on replay only; S7 (second person runs the demo) and S8 (move to three laptops by configuration) are still pending.

---

## 11. Next development phases

None of these is done. They are a realistic order, not a schedule.

1. **Resolve the important defects:** make detector status visible (B-01), correct or hide the placeholder pages, harden ingest against malformed events, protect the reset endpoint.
2. **Prepare controlled VMware networking:** restore the host-only network so Windows and the two VMs can reach each other; document the port plan; keep the system read-only.
3. **Connect ArduPilot SITL:** run the simulator on the `uav` VM, send telemetry to the monitor, confirm records flow into the backend (`/api/status` shows `records_total` rising).
4. **Validate live telemetry and detection:** run the four scenarios live; check whether the autopilot reports (0, 0) on GPS loss; decide how stale or missing GPS should be attributed; add roll, pitch and barometer to the feed so R7 and R4 are real.
5. **Complete end-to-end dashboard verification:** automated browser tests, remove or label placeholder content, test outage and recovery with the real monitor.
6. **Prepare the controlled demonstration:** scripted scenarios, a second person running them (S7), the three-machine configuration (S8). Real-aircraft testing remains a separate, risk-controlled activity.

---

## 12. Professor meeting summary

**What we built (30 seconds).** A read-only ground monitor for a drone. Telemetry is normalised, checked by the monitor's rules and by a seven-rule anomaly detector, each finding becomes an alert with evidence, is tied to the mission (nearest waypoint and consequence),
grouped into incidents with an experimental risk score, and shown on a dashboard where the operator can acknowledge warnings and record decisions in an audit log. The detector and the mission-impact engine are teammates' work, integrated unchanged and checked by checksum.

**Why it is useful.** It makes GPS spoofing, drift and jamming visible and understandable, and says what they mean for the mission instead of just printing numbers; it also shows how a human decision is recorded without ever letting software command the aircraft.

**What we can demonstrate today** (all on replay, no simulator). From `D:\VMware WorkStation\VM_shared_Folder\UAV_Project\UAV-ARES`; open `http://127.0.0.1:8000/ui/?mode=live` after each start; stop the server with Ctrl+C between runs.
All commands were tested on 2026-11-27.

| Demo | Command | What you will see |
|---|---|---|
| 1. The test evidence | `python run_tests.py` (about 15 s) | six PASS lines and "ALL SUITES PASSED" |
| 2. Real GPS step jump | `python main.py --feed-dir results\demo_real\sc01_step_jump\logs` | three critical incidents R1, R5, R6 with evidence (for example an implied GPS speed of about 588 m/s against the 55 m/s limit) and impact sentences near WP3; click an incident to see the details and risk |
| 3. Normal flight | `python main.py --feed-dir results\demo_real\normal\logs` | no incidents: the system stays quiet |
| 4. Slow drift / GPS degradation | `...\sc01b_slow_drift\logs` and `...\sc02_gps_degradation\logs` | R6, and R3 |
| 5. Operator workflow | terminal 1: `set PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH = "src"`) then `python -m ares_backend.demo --tlog results\demo_tlogs\warn_long.tlog --mission results\demo_tlogs\synthetic_route.waypoints --speed 2 --out results\demo\live1 --port 8031`; terminal 2, after about 6 s: `python main.py --feed-dir results\demo\live1\logs --mission results\demo_tlogs\synthetic_route.waypoints --no-detector` | after about 20 s a WARNING course-deviation incident appears and stays open for roughly 40 s (the replay then ends and the warning resolves, and a resolved incident can no longer be acknowledged): select it, click Acknowledge, then Approve; both are written to `results\ops\operator_actions.jsonl`. The detector is switched off here on purpose because this synthetic recording has artificial altitude and position steps that would show confusing R4 and R1 alerts |

If you start a demo while the monitor result looks wrong, check `http://127.0.0.1:8000/api/status`: `detector.loaded` and `mission_impact.loaded` should both be `true` for demos 2 to 4.

**What is not ready (say this plainly).** No simulator connection yet, so nothing has run on live telemetry. R7 cannot work on live data. Some dashboard pages (Defense, parts of UAVs and Analytics, trend lines, photo panel) are placeholders. There is no login, and the operator id is a placeholder.
Detection quality is evidenced by one real normal flight and three injected attacks only. Nothing here has been validated for a real aircraft.

**Five likely questions and accurate answers**

1. *How do you know the detector works, and how accurate is it?*
   Through our pipeline it reproduces which rules Yassin documented for each recording: no alerts on the normal flight, and R1+R5+R6, R6 and R3 on the three attacks. His documented timings are: step jump detected immediately, slow drift after about 11 s, GPS degradation after about 0.5 s,
   and a smallest reliably detected position jump of about 15 m. We reproduced the detections, but we did not re-measure those timings or the 15 m figure ourselves.
   But this is one real normal flight with software-injected attacks. We have no real attack data, and the false-alarm rate on other flights is unknown. Injection can flatter a detector, so we describe these as preliminary results.

2. *Could this system endanger the aircraft or control it?*
   No by design: it only reads telemetry. A search of all runtime code found no MAVLink send or command call; the only sender is a test tool that feeds the monitor. Operator acknowledgements are records for humans. It does not touch failsafes.
   We have not tested it on a real aircraft, so we make no claim about real flight.

3. *What attacks does it detect, and what does it miss?*
   It detects telemetry-level signs of GPS spoofing (jumps and drift), GPS degradation or jamming, GPS versus inertial divergence, airspeed mismatch, vertical anomalies, and (on recorded data) attitude anomalies, plus link loss and stale or invalid GPS through the monitor.
   It does not check message authenticity, replayed or duplicated packets, parameter changes or other link-level attacks (the dashboard's Defense page lists such rules, but they are not implemented). Drift slower than about 4.5 m/s, and drift while circling, can be missed.

4. *Where is the AI in "AI-assisted"?*
   Today the detection is rule-based with thresholds calibrated on a recorded flight; the SRS lists an AI layer (explanation, correlation, recommendation) as an optional extension that is not part of the core path. The "assisted" part currently means explanations, mission impact and an explainable risk score, not machine learning.

5. *What on the dashboard is real, and what is not?*
   The incidents, evidence, impact sentences, risk score, map (position, track, route, anomaly), flight status and the operator actions are real backend data. The Defense page, the small trend lines, the Analytics page when nothing is selected, some fixed text on the UAVs page and the photo panel are demonstration content from the original dashboard design and are being flagged for removal.
   We found this in a code audit and prefer to tell you.

---

## 13. Glossary

| Term | Meaning |
|---|---|
| **UAV** | Unmanned aerial vehicle (a drone). Here a fixed-wing aircraft flown by the ArduPilot autopilot (ArduPlane) |
| **Telemetry** | The stream of measurements the aircraft sends to the ground: position, speed, GPS quality, flight mode and so on |
| **MAVLink** | The message protocol drones use to send telemetry and receive commands. UAV-ARES only reads it |
| **Normalization** | Converting differently shaped, differently scaled messages into one clean record, with "unknown" marked as unknown (never as zero) |
| **EKF** | Extended Kalman Filter: the autopilot's fused estimate of its position, combining GPS and inertial sensors. Comparing it with raw GPS reveals spoofing |
| **GPS spoofing / jamming** | Spoofing: feeding the receiver false positions. Jamming: drowning the signal so it degrades or is lost |
| **Anomaly detection** | Finding behaviour that does not match what is physically or statistically expected. Here, with fixed rules and thresholds |
| **Rule / threshold / persistence** | A rule checks one condition; the threshold is the limit; persistence means the condition must hold for several samples before an alert is raised |
| **Event** | One record of something that happened: an alert changing state |
| **Alert** | A detection with an id, rule, severity, evidence and a life cycle: TRIGGERED, ACTIVE, RESOLVED |
| **Incident** | What the operator sees: all events of one rule grouped together, with a status (OPEN, ACKNOWLEDGED, RESOLVED) |
| **Severity** | INFO, WARNING or CRITICAL. Critical incidents cannot be acknowledged or silenced |
| **Risk score** | An experimental 0 to 1 number combining severity, link health, failing checks and duration. Not a probability of attack |
| **Mission impact** | The nearest waypoint and a sentence saying what the alert means for the planned route |
| **Replay** | Feeding a recorded flight (a `.tlog` file or recorded data) through the system instead of a live aircraft |
| **SITL** | Software In The Loop: the real autopilot software running on a computer with a simulated aircraft, used to test safely |
| **Audit log** | An append-only record of operator actions (who, what, when). Here a text file; not yet tamper-proof |
| **Vendored code** | Teammates' code copied into the project unchanged, with checksums proving it was not edited |
| **FAR / TTD** | False alarm rate (false alerts per flight hour) and time to detect (how long after an attack begins the alert appears) |
