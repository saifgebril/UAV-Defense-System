# Tomorrow's run: SITL test flight (the short version)

Tested on 2026-11-27. Defensive VM user `saif` (192.168.94.137), UAV VM user `saifgebril` (192.168.94.136). Both on VMnet8, they ping each other. Read-only: ARES never commands the aircraft; flight commands are typed by you in MAVProxy only.

## 1. Defensive VM (terminal)
    ~/UAV-ARES/start_ground.sh          # starts monitor + backend, prints detector/impact loaded
    # stop later with: ~/UAV-ARES/start_ground.sh stop
Open Firefox: `http://127.0.0.1:8000/ui/?mode=live` (the Windows host cannot reach the VMs).
Do NOT run `~/start_listener.sh` at the same time (it also uses UDP 14550).

## 2. UAV VM (terminal)
    cd ~/ardupilot && ./Tools/autotest/sim_vehicle.py -v ArduPlane --console --map --out=udp:192.168.94.137:14550
Wait about 1 minute for GPS/EKF. The aircraft stays on the ground until you fly it.

## 3. Fly (type at the MAVProxy prompt)
    wp load /home/saifgebril/demo_course.waypoints
    wp list
    arm throttle
    mode auto
When done: `mode RTL`.

## Notes
- If the IPs changed (DHCP), run `ip a` in both VMs and update the `--out=udp:<defensive IP>:14550` address.
- The VM has no internet. Python packages are in `D:\VMware WorkStation\VM_shared_Folder\wheels_py312` (offline install).
- Expect possible M1 course-deviation warnings (small rectangle, plane turns wide). Record them as findings.
- Check `http://127.0.0.1:8000/api/status` (in the VM): `detector.loaded` and `mission_impact.loaded` must be true.