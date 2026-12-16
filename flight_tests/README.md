# UAV-ARES test flights: a training/test dataset for the ML (and the rule detector)

10 scripted ArduPlane **SITL** flights. Every flight is recorded as a `.tlog` and comes with a `.truth.json` saying exactly when each attack/fault happened (format of Belal's `tools/score_results.py`).

**Simulation only.** `fly.py` connects only to a simulator on the same machine (`127.0.0.1`) and refuses to fly unless the vehicle has SITL-only `SIM_*` parameters. The GPS faults are SITL's built-in simulation parameters, not radio. It is a scripted test pilot (it replaces typing in MAVProxy), not part of the ground system, and the ground system still sends nothing.

## The flights

| # | Name | Split | What it is | Rules it stresses |
|---|---|---|---|---|
| 1 | `tf01_normal_rect` | train | rectangle mission, calm air, ~8 min | baseline: 0 alerts |
| 2 | `tf02_normal_wind` | train | 10 m/s wind + turbulence | R2, R6 false alarms |
| 3 | `tf03_normal_aggressive` | train | 60° roll limit, 90 m climbs/dives each leg | R1, R4, R7 false alarms |
| 4 | `tf04_normal_long_land` | train | takeoff, 2 laps, loiter, approach, auto-landing | guards on every phase |
| 5 | `tf05_normal_weak_gps` | train | 7 sats, 1 m GPS noise, HDOP 2 (legal) | R3, R5 near their limits |
| 6 | `tf06_normal_strong_gps_crosswind` | train | 2nd site, 1.2 km circuit at 200 m, 14 sats, crosswind | variety for the ML |
| 7 | `tf07_normal_mixed` | train | 2nd site, manoeuvring in gusty wind, 9 sats | variety for the ML |
| 8 | `tf08_attack_jump_wind` | test | GPS jumps ~130 m (20 s) and ~55 m (15 s), in wind | R1, R5 |
| 9 | `tf09_attack_drift` | test | drift ramped 30 s to ~155 m, held 60 s | R6 (rate + held latch) |
| 10 | `tf10_fault_degrade_dropout` | test | 5→3 sats + HDOP 4 (35 s), later GPS off 15 s | R3; R1/R5/R6 must stay quiet on the outage |

Why mostly normal flights: `ares_ml` learns "normal" from normal flights only (attack flights are never used for training). Until now it was trained on one 3.6-minute flight. These give it ~60 min with different wind, manoeuvres, altitudes, satellite counts and two locations. Satellites and EPH are model features, so varying them matters.

## Run it (GradUbuntu VM, where ArduPilot is installed)

```bash
cd ~/flight_tests                     # this folder, copied into the VM
pip3 install --user pymavlink         # usually already there with MAVProxy

# 1. one-minute check: which SITL parameter names this ArduPilot uses
cd ~/ardupilot && Tools/autotest/sim_vehicle.py -v ArduPlane -w --no-mavproxy &
sleep 60; cd ~/flight_tests && python3 fly.py --list-params; pkill -f build/sitl/bin/arduplane
#    any MISSING line is skipped in the flights (the run still works); tell Yassin which

# 2. try one flight first (~9 min)
./run_all.sh tf01_normal_rect

# 3. all 10 (~1 h 40 min, unattended; first run also builds SITL)
./run_all.sh

# 4. package for Tamer: CSVs + is_attack column + manifest + zip
python3 package_dataset.py --flights ~/ares_flights --out ~/ares_dataset
```

If ArduPilot is not in `~/ardupilot`: `ARDUPILOT=/path/to/ardupilot ./run_all.sh`.
Each flight starts a fresh, wiped simulator (`-w`) at real-time speed (`--speedup 1`). Do not speed it up: the detectors and the truth times use wall-clock time.

Output: `~/ares_flights/` (tlog, truth, events log, `sim_logs/`) and `~/ares_dataset.zip`.
Check `~/ares_dataset/SUMMARY.md`: every flight should say `-` under problems.

## What to send

- **Tamer (ML):** `ares_dataset.zip`. `manifest.json` lists each flight as `train` or `test`. CSV columns match `data/processed/normal_flight_01.csv` plus `is_attack`.
- **Belal (scorer):** the same folder works directly: `python tools/score_results.py --flights ~/ares_dataset`.
- Flight recordings do not go into git (team rule): share them in the team folder.

## Known limits

- `fly.py` is tested against a fake local vehicle (parameters, telemetry, tlog recording, timing). Mission upload, arming and the full flights have **not** run on real SITL yet. Run `tf01` first and report what happens.
- `telemetry_reader` drops rows with GPS fix below 3D, so a GPS outage is a gap in the CSV. The `.tlog` keeps everything. The live monitor path behaves differently (stale GPS, audit D-04).
- SITL's GPS glitch moves the raw GPS. The EKF may follow it or reject it, depending on the ArduPilot version. Whatever it does is part of the result.
- Files: `flights.py` (the 10 flights, edit there), `fly.py` (one flight), `run_all.sh` (all), `package_dataset.py` (dataset).
