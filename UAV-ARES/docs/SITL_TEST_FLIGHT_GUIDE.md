# UAV-ARES: test flight with ArduPilot SITL, step by step

**Goal:** fly a simulated ArduPlane in the `uav` VM and watch UAV-ARES (monitor, detector, mission impact, dashboard) react in the defensive VM.

**Honest status:** the ground-system steps (Parts 1 and 2) are the same ones tested on replay. The simulator steps (Parts 3 to 7) are standard ArduPilot usage that **has not been run in this project yet**. Treat the first run as an experiment and write down what happens, including surprises.

**Safety:** this is a simulation only. UAV-ARES never sends anything to the aircraft. Every flight command in this guide is typed by **you** in the MAVProxy console of the simulator.

| Machine | Role | Address (checked 2026-11-27) |
|---|---|---|
| `uav` VM (`UAV-Defense-Ubuntu`) | ArduPilot SITL + MAVProxy | `192.168.94.136` |
| defensive VM (`UAV_defensive`) | monitor + backend + dashboard | `192.168.94.137` |
| Windows host | only runs VMware | cannot reach either VM (see Part 0) |

Addresses come from DHCP. Re-check them with `ip a` inside each VM before you start, and replace `<DEF_IP>` below with the defensive VM's address.

---

## Part 0. Before you start (10 minutes)

1. Power on both VMs.
2. **VM to VM network.** In the `uav` VM terminal: `ping -c 3 <DEF_IP>` (and the reverse). It must answer. If not, in VMware open each VM's settings, Network Adapter, and put **both on the same network type** (for example both NAT), then restart networking. Do not change VMware's global network settings.
3. **The Windows host cannot reach the VMs** (its host-only adapter is missing). You do not need it: open the dashboard in a browser **inside the defensive VM**.
4. **Firewall (defensive VM):** `sudo ufw status`. If it is active: `sudo ufw allow 14550/udp`.
5. **Simulator present (uav VM):** `which sim_vehicle.py` or look for `~/ardupilot/Tools/autotest/sim_vehicle.py`. If it is missing, stop and tell me; installing ArduPilot SITL is a separate job.
6. **Internet in the defensive VM** (needed once for `pip`).

---

## Part 1. Prepare the defensive VM (once)

```bash
# 1. find the shared folder and copy the project to the VM's own disk
ls /mnt/hgfs                      # shows the share name, e.g. VM_shared_Folder
cp -r /mnt/hgfs/VM_shared_Folder/UAV_Project/UAV-ARES ~/UAV-ARES
cd ~/UAV-ARES
find . -name __pycache__ -prune -exec rm -rf {} +

# 2. Python environment
sudo apt install -y python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. prove the install works (skip the Node suite)
python run_tests.py --quick       # expect: ALL SUITES PASSED
```

If `/mnt/hgfs` is empty: `sudo vmhgfs-fuse .host:/ /mnt/hgfs -o allow_other`.
Copying to `~/UAV-ARES` avoids file-watching and permission problems on the shared folder.

---

## Part 2. Start the ground system (defensive VM)

Open **three terminals** in `~/UAV-ARES` (in each: `source .venv/bin/activate`).

If an earlier run left files, move them aside (nothing is deleted):

```bash
[ -d results/vm/logs ] && mv results/vm/logs results/vm/logs_old_$(date +%s)
```

**Terminal A: monitor** (listens for the simulator on UDP 14550)

```bash
export PYTHONPATH=src
python -m course_monitor --config examples/monitor.vm.yaml --no-open
```

It prints a status line every second. Before the simulator starts, a link-loss message is normal.

**Terminal B: backend and dashboard**

```bash
python main.py --provenance live
```

The banner prints the dashboard address. Then check, in terminal C:

```bash
curl -s http://127.0.0.1:8000/api/status | python3 -m json.tool | head -40
```

Both `detector.loaded` and `mission_impact.loaded` **must be `true`** (the dashboard does not show this, see the audit). `records_total` is 0 until the simulator runs.

**Browser (inside the defensive VM):** open `http://127.0.0.1:8000/ui/?mode=live`. It should say LIVE and show no incidents yet.

---

## Part 3. Start the simulator (uav VM)

```bash
cd ~/ardupilot          # wherever it is installed
Tools/autotest/sim_vehicle.py -v ArduPlane -w --console --map \
    --out udp:<DEF_IP>:14550
```

- `-w` wipes saved parameters so every run starts clean (use it for the first run).
- `--out` copies all telemetry to the defensive VM. The first build can take several minutes.
- You will get a MAVProxy prompt (you type flight commands here) and a map window.
- The default home is CMAC (-35.363262, 149.165237), which matches `examples/demo_course.waypoints`.

Wait for the console to show a GPS fix and "EKF ... is using GPS" (30 to 90 seconds).

---

## Part 4. Check the data is flowing

On the defensive VM:

| Check | Expect |
|---|---|
| Terminal A (monitor) | status lines show position and GPS status |
| `curl -s http://127.0.0.1:8000/api/status` | `records_total` rising, `telemetry_age_s` small, `detector.loaded` true |
| Dashboard | the aircraft appears on the map; the link badge is HEALTHY |

If nothing arrives, run `sudo tcpdump -i any udp port 14550 -c 5` on the defensive VM. No packets means a network or firewall problem; packets but no records means check the monitor's `system_id: 1` and its connection line.

---

## Part 5. Fly the test mission (uav VM, MAVProxy prompt)

The mission file is the one the monitor and backend already use. It has a takeoff item to 60 m and a small rectangle of about 320 m by 220 m.

```text
wp load /mnt/hgfs/VM_shared_Folder/UAV_Project/UAV-ARES/examples/demo_course.waypoints
wp list                  # 7 items expected
arm throttle             # if refused: wait for the GPS/EKF messages, then retry
mode auto                # takes off and flies the rectangle
```

Watch the dashboard. When the mission ends, type `mode RTL` (then `mode LOITER` if you want it to circle) or close the simulator.

**What to expect on a normal flight (a prediction, not a result):**
- the aircraft, its track and the planned route on the map; mode changes to AUTO; the detector stays quiet after its 10 s start-up and once the aircraft is armed and above 5 m;
- **possible M1 course-deviation warnings:** the rectangle is small for a plane that turns about 80 m. The monitor allows 30 m plus a 35 m corner allowance. A warning here is a genuine finding about the threshold, not a crash;
- R7 cannot work (the live feed has no roll or pitch) and R4 uses the EKF altitude as its "barometer": check `detector.input_gaps` in `/api/status`.

Click an incident to see the evidence, impact sentence and risk. On a WARNING you can click Acknowledge, then Approve; both go to `results/ops/operator_actions.jsonl`.

---

## Part 6. Optional experiments (after a clean normal flight)

Parameter names **differ between ArduPilot versions**. First list what your version has, at the MAVProxy prompt:

```text
param show SIM_GPS*
param show *GLTCH*
```

Older versions use `SIM_GPS_GLITCH_X`, `SIM_GPS_NUMSATS`, `SIM_GPS_DISABLE`; newer ones use `SIM_GPS1_GLTCH_X`, `SIM_GPS1_NUMSATS`, `SIM_GPS1_ENABLE`. Use the names you see. Do **one experiment at a time**, then restore the value and wait for the incident to resolve.

| Experiment | How | What we predict |
|---|---|---|
| GPS jump | set the glitch parameter X (or Y) to `0.001` (about 100 m); set it back to `0` afterwards | R1 and R5 raise CRITICAL incidents with impact text. The autopilot's own filter may react, so the result is uncertain |
| GPS degradation | set the number of satellites to `3`; restore to `10` | R3 (GPS health). M3 only if the fix type also drops below 3 |
| GPS lost | disable the GPS parameter; re-enable it | M2 (stale GPS). The audit predicts the detector also raises **R5 and R6 labelled "spoofing"** for a plain dropout (finding D-04). Observing this live is useful evidence |
| Link loss and recovery | `output list`, then `output remove <number of the udp:<DEF_IP> line>`; later `output add udp:<DEF_IP>:14550` | M4 link loss, then resolved on recovery |

Write down for each: what happened, the rule IDs, the time to detect, and anything unexpected.

---

## Part 7. Stopping and repeating

1. Close the simulator (Ctrl+C in its terminal) and stop `main.py` and the monitor (Ctrl+C).
2. **Each monitor start creates a new feed file**, and the backend resets its display when it sees it. Restart the monitor (and, if you like, the backend) for each new run.
3. Keep the evidence: the simulator writes `mav.tlog` in its working folder. You can replay it later offline with
   `python -m ares_backend.demo --tlog mav.tlog --mission examples/demo_course.waypoints --speed 2 --out results/demo/run1` (with `PYTHONPATH=src`). The monitor's feed and alert files are in `results/vm/logs/`.

---

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Monitor shows no data | wrong `<DEF_IP>`; firewall (Part 0); another program bound to UDP 14550 (`sudo ss -lunp | grep 14550`); the VMs are on different networks |
| `records_total` stays 0 but the monitor has data | the backend reads a different folder: both must use `results/vm/logs`. Start the backend from `~/UAV-ARES` |
| `detector.loaded` is false | run from the project folder; check that `vendor/` exists and `python run_tests.py --quick` passes |
| Dashboard empty or shows demo data | use the address with `?mode=live` |
| Dashboard shows old data | an old feed file; stop everything, move `results/vm/logs` aside, restart the monitor first |
| `arm throttle` refused | wait for GPS and EKF to settle; read the PreArm message in the console |
| Acknowledge refused | only active WARNINGS can be acknowledged (not CRITICAL, not resolved) |
| Mode shows `MODE(0x...)` | the monitor could not name that mode; the real mode is in the MAVProxy prompt |
| Lots of M1 warnings in normal flight | the rectangle is tight; record it as a finding (threshold 30 m plus corner allowance 35 m) |

## What to bring back
Screenshots of the dashboard at each stage, the output of `/api/status`, the contents of `results/vm/logs` and `results/ops/operator_actions.jsonl`, `mav.tlog`, and your notes on every experiment. That is the evidence for the report that the live path works, or the list of what to fix.
