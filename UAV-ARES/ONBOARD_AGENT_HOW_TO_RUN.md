# Onboard agent: how to run (for Seif Osama)

What it is: `ares_agent`, a process on VM1 next to SITL. It runs the rule detector + ML model on the MAVLink stream,
notices a lost ground link, and may request ONE thing: a flight-mode change (CIRCLE / RTL / LOITER / AUTO).
Everything it decides goes to `agent_logs/agent_decisions.jsonl`; live state in `agent_logs/agent_status.json`.

## Setup
    pip install pymavlink pyyaml numpy scikit-learn joblib
    export PYTHONPATH=src
    python -m pytest tests/ares_agent -q        # 16 tests must pass, no SITL needed
    python -m ares_ml.train                     # ONCE: writes models/ares_ml.joblib

Copy that one `models/ares_ml.joblib` to both VMs (same file = same model on the ground and onboard; the agent never
trains). The backend uses it via `ml.model_file: "../models/ares_ml.joblib"` in `configs/backend.yaml`. Check
`agent_logs/agent_status.json` -> `detectors.notes`: it shows "ML loaded from ... sha256 XXXX"; the sha must be the same
on both VMs. If the file is missing, the ML is off (rules still run) and the note says so.

## Run
1. Start SITL + MAVProxy with an extra output for the agent:  `--out 127.0.0.1:14553`
2. `python -m ares_agent --config configs/agent.yaml --dry-run`   (first run: decisions logged, nothing sent)
3. Remove `--dry-run` for the real demo.

## Demo
- Link cut: `touch /tmp/ares_link_lost` (restore: `rm /tmp/ares_link_lost`). Also triggers if the GCS heartbeat stops for 5 s.
- Run 1 (no agent): GPS spoof + link cut -> built-in failsafe RTL flies toward the fake position.
- Run 2 (agent on): same attack -> log shows `attack_suspected`, `link_lost`, `decision ... CIRCLE`, `mode_change_confirmed`.
- Spoof must be applied inside SITL (SIM_GPS_* parameters), not by replaying files.

## Check these on real SITL (not verified yet)
- Does MAVProxy forward the GCS heartbeat to the agent port? If not, rely on the `force_file` switch.
- Does CIRCLE keep working with a spoofed/no GPS in your ArduPilot version?
- Mode confirmation: look for `mode_change_confirmed` after each `decision` with outcome `sent`.

## Safety (enforced in code, tested)
Only allow-listed mode changes; never arms, sets params or uploads missions; refuses non-local endpoints; `sitl_only` must be true;
max 3 actions, 15 s cooldown; every decision logged. The only sending code is `src/ares_agent/link.py`.
