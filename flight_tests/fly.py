#!/usr/bin/env python3
"""Fly one UAV-ARES test flight in ArduPlane SITL and record it.

    python3 fly.py --flight tf06_attack_jump --out ~/ares_flights
    python3 fly.py --list-params          # show which SITL parameter names this ArduPilot uses

Writes, per flight:
    <out>/<name>.tlog         every MAVLink message received (tlog format, wall-clock stamps)
    <out>/<name>.truth.json   attack windows in tools/score_results.py format (time_ref log_start)
    <out>/<name>.events.jsonl every action taken, with log-relative times

SIMULATION ONLY. It connects to a simulator on this machine (127.0.0.1 / localhost)
and refuses to fly unless the vehicle has SITL-only SIM_* parameters. It is a scripted
test pilot that replaces typing in MAVProxy; it is not part of the UAV-ARES ground system.
Run SITL at real-time speed (no --speedup): truth times and the detectors use wall-clock time.
"""
from __future__ import annotations

import argparse
import json
import math
import queue
import struct
import sys
import threading
import time
from pathlib import Path

from pymavlink import mavutil

import flights as F

# Recording clock: wall time read ONCE, then advanced with the monotonic clock. A VM's
# NTP service can step the wall clock back mid-flight (seen: -1.4 s at 411 s in tf01),
# which in a wall-stamped tlog looks like a 290 m/s GPS jump. This clock never steps.
_WALL0, _MONO0 = time.time(), time.monotonic()


def now() -> float:
    return _WALL0 + (time.monotonic() - _MONO0)


LOCAL_HOSTS = ("127.0.0.1", "localhost")
STREAM_HZ = 5
EARTH_R = 6371000.0


def offset_latlon(lat0, lon0, north_m, east_m):
    lat = lat0 + math.degrees(north_m / EARTH_R)
    lon = lon0 + math.degrees(east_m / (EARTH_R * math.cos(math.radians(lat0))))
    return lat, lon


def check_local(conn: str) -> None:
    host = conn.split(":")[1] if conn.count(":") >= 2 else ""
    if host not in LOCAL_HOSTS:
        sys.exit(f"refusing to connect to {conn!r}: only a local simulator (127.0.0.1) is allowed")


class Link:
    """MAVLink connection with a reader thread that never stops reading.

    Continuous reading matters: messages left in the socket buffer would be
    stamped late in the tlog and look like GPS packet bunching to the detector."""

    def __init__(self, conn: str, tlog: Path | None):
        self.m = mavutil.mavlink_connection(conn, source_system=255, source_component=190)
        self.tlog_f = open(tlog, "wb") if tlog is not None else None
        self.tlog_lock = threading.Lock()
        self.latest: dict = {}
        self.params: dict = {}
        self.mission_q: queue.Queue = queue.Queue()
        self.statustext: list = []
        self.cv = threading.Condition()
        self.running = True
        self.first_wall = None
        hb = self.m.wait_heartbeat(timeout=120)
        if hb is None:
            raise SystemExit("no heartbeat from the simulator within 120 s")
        self.ts, self.tc = self.m.target_system, self.m.target_component
        self.first_wall = self._log(hb)
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()
        threading.Thread(target=self._gcs_heartbeat, daemon=True).start()

    def _log(self, msg) -> float:
        """Append one message to the tlog (8-byte big-endian usec stamp + raw bytes)."""
        ts = now()
        if self.tlog_f is not None:
            with self.tlog_lock:
                self.tlog_f.write(struct.pack(">Q", int(ts * 1e6)) + msg.get_msgbuf())
        return ts

    def _reader(self):
        last_flush = now()
        while self.running:
            if self.tlog_f is not None and now() - last_flush > 2.0:
                with self.tlog_lock:
                    self.tlog_f.flush()         # a crash loses at most ~2 s of recording
                last_flush = now()
            msg = self.m.recv_match(blocking=True, timeout=0.2)
            if msg is None:
                continue
            t = msg.get_type()
            if t == "BAD_DATA":
                continue
            self._log(msg)
            with self.cv:
                self.latest[t] = msg
                if t == "PARAM_VALUE":
                    self.params[msg.param_id.rstrip("\x00")] = msg.param_value
                elif t in ("MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK"):
                    self.mission_q.put(msg)
                elif t == "STATUSTEXT":
                    self.statustext.append(msg.text)
                    print(f"  [sitl] {msg.text}")
                self.cv.notify_all()

    def _gcs_heartbeat(self):
        while self.running:
            self.m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
            time.sleep(1.0)

    def close(self):
        self.running = False
        self.thread.join(timeout=2.0)
        if self.tlog_f is not None:
            with self.tlog_lock:
                self.tlog_f.close()
            self.tlog_f = None
        self.m.close()

    # -- helpers ---------------------------------------------------------------
    def request_streams(self):
        self.m.mav.request_data_stream_send(self.ts, self.tc, mavutil.mavlink.MAV_DATA_STREAM_ALL, STREAM_HZ, 1)
        for msg_id in (24, 33, 74, 30, 1):   # GPS_RAW_INT, GLOBAL_POSITION_INT, VFR_HUD, ATTITUDE, SYS_STATUS
            self.m.mav.command_long_send(self.ts, self.tc, mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
                                         msg_id, 1e6 / STREAM_HZ, 0, 0, 0, 0, 0)

    def read_param(self, name: str, timeout: float = 1.0, tries: int = 2):
        for _ in range(tries):
            with self.cv:
                self.params.pop(name, None)
            self.m.mav.param_request_read_send(self.ts, self.tc, name.encode(), -1)
            end = now() + timeout
            with self.cv:
                while name not in self.params and now() < end:
                    self.cv.wait(0.2)
                if name in self.params:
                    return self.params[name]
        return None

    def set_param(self, name: str, value: float) -> bool:
        for _ in range(5):
            with self.cv:
                self.params.pop(name, None)
            self.m.mav.param_set_send(self.ts, self.tc, name.encode(), float(value),
                                      mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
            end = now() + 1.5
            with self.cv:
                while name not in self.params and now() < end:
                    self.cv.wait(0.1)
                got = self.params.get(name)
            if got is not None and abs(got - value) <= 1e-6 + 1e-4 * abs(value):
                return True
        return False

    def get(self, mtype):
        with self.cv:
            return self.latest.get(mtype)

    def armed(self) -> bool:
        hb = self.get("HEARTBEAT")
        return bool(hb and hb.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)

    def alt_rel(self) -> float:
        gp = self.get("GLOBAL_POSITION_INT")
        return gp.relative_alt / 1000.0 if gp else 0.0

    def set_mode(self, mode: str):
        mapping = self.m.mode_mapping() or {}
        if mode not in mapping:
            raise SystemExit(f"mode {mode} unknown to this firmware")
        self.m.mav.set_mode_send(self.ts, mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mapping[mode])

    def arm(self):
        self.m.mav.command_long_send(self.ts, self.tc, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
                                     0, 1, 0, 0, 0, 0, 0, 0)


class SimParams:
    """Maps the logical names in flights.py to this firmware's parameter names."""

    def __init__(self, link: Link):
        self.link = link
        self.names: dict = {}
        for logical, cands in F.PARAM_CANDIDATES.items():
            for name, scale in cands:
                if link.read_param(name) is not None:
                    self.names[logical] = (name, scale)
                    break
        self.gps_enable = None
        for name, off, on in F.GPS_ENABLE_CANDIDATES:
            if link.read_param(name) is not None:
                self.gps_enable = (name, off, on)
                break

    def is_sitl(self) -> bool:
        return "gps_numsats" in self.names or "wind_spd" in self.names

    def set(self, logical: str, value: float) -> str:
        if logical not in self.names:
            return f"SKIPPED {logical} (no such parameter in this firmware)"
        name, scale = self.names[logical]
        ok = self.link.set_param(name, value * scale)
        return f"{name}={value * scale:g}" + ("" if ok else " (NOT CONFIRMED)")

    def gps(self, on: bool) -> str:
        if self.gps_enable is None:
            return "SKIPPED gps on/off (no GPS enable/disable parameter)"
        name, off, val_on = self.gps_enable
        v = val_on if on else off
        ok = self.link.set_param(name, v)
        return f"{name}={v:g}" + ("" if ok else " (NOT CONFIRMED)")


def upload_mission(link: Link, mission_key: str, home_lat: float, home_lon: float):
    C = mavutil.mavlink
    items = [(C.MAV_CMD_NAV_WAYPOINT, C.MAV_FRAME_GLOBAL, 0, 0, 0, 0, home_lat, home_lon, 0)]   # 0 = home
    for kind, n, e, alt, extra in F.MISSIONS[mission_key]:
        lat, lon = offset_latlon(home_lat, home_lon, n, e)
        rel = C.MAV_FRAME_GLOBAL_RELATIVE_ALT
        if kind == "takeoff":
            items.append((C.MAV_CMD_NAV_TAKEOFF, rel, 15, 0, 0, 0, lat, lon, alt))
        elif kind == "wp":
            items.append((C.MAV_CMD_NAV_WAYPOINT, rel, 0, 0, 0, 0, lat, lon, alt))
        elif kind == "jump":
            items.append((C.MAV_CMD_DO_JUMP, rel, extra["to"], extra["repeat"], 0, 0, 0, 0, 0))
        elif kind == "loiter_turns":
            items.append((C.MAV_CMD_NAV_LOITER_TURNS, rel, extra["turns"], 0, extra["radius"], 0, lat, lon, alt))
        elif kind == "land_start":
            items.append((C.MAV_CMD_DO_LAND_START, rel, 0, 0, 0, 0, lat, lon, 0))
        elif kind == "land":
            items.append((C.MAV_CMD_NAV_LAND, rel, 0, 0, 0, 0, lat, lon, 0))
        else:
            raise ValueError(kind)

    while not link.mission_q.empty():
        link.mission_q.get_nowait()
    link.m.mav.mission_count_send(link.ts, link.tc, len(items), 0)
    deadline = now() + 30
    while now() < deadline:
        try:
            msg = link.mission_q.get(timeout=2)
        except queue.Empty:
            link.m.mav.mission_count_send(link.ts, link.tc, len(items), 0)
            continue
        if msg.get_type() == "MISSION_ACK":
            if msg.type == C.MAV_MISSION_ACCEPTED:
                return len(items)
            raise SystemExit(f"mission rejected (MISSION_ACK type {msg.type})")
        seq = msg.seq
        cmd, frame, p1, p2, p3, p4, lat, lon, alt = items[seq]
        link.m.mav.mission_item_int_send(link.ts, link.tc, seq, frame, cmd, 0, 1, p1, p2, p3, p4,
                                         int(round(lat * 1e7)), int(round(lon * 1e7)), alt, 0)
    raise SystemExit("mission upload timed out")


class Recorder:
    def __init__(self, link: Link, events_path: Path):
        self.link = link
        self.f = open(events_path, "w", encoding="utf-8")
        self.attacks: list = []
        self.open_attack = None

    def rel(self, wall: float) -> float:
        return round(wall - (self.link.first_wall or wall), 2)

    def log(self, what: str, **kw):
        wall = now()
        rec = {"t_log_s": self.rel(wall), "wall": round(wall, 3), "event": what, **kw}
        self.f.write(json.dumps(rec) + "\n")
        self.f.flush()
        print(f"  [{rec['t_log_s']:7.1f}s] {what} {kw if kw else ''}")
        return wall

    def start_attack(self, atype: str, note: str, settings: dict, wall: float):
        if self.open_attack:
            self.end_attack(wall)
        self.open_attack = {"type": atype, "start_wall": wall, "params": {"note": note, **settings}}

    def end_attack(self, wall: float):
        if self.open_attack:
            self.open_attack["end_wall"] = wall
            self.attacks.append(self.open_attack)
            self.open_attack = None

    def close(self):
        self.f.close()


def wait_until(pred, timeout: float, what: str, poll: float = 0.2) -> bool:
    end = now() + timeout
    while now() < end:
        if pred():
            return True
        time.sleep(poll)
    print(f"  timeout waiting for: {what}")
    return False


def fly(flight: dict, conn: str, out: Path) -> int:
    name = flight["name"]
    out.mkdir(parents=True, exist_ok=True)
    tlog = out / f"{name}.tlog"
    print(f"=== {name}: {flight['purpose']}")
    link = Link(conn, tlog)
    rec = Recorder(link, out / f"{name}.events.jsonl")
    sim = None
    try:
        link.request_streams()
        sim = SimParams(link)
        if not sim.is_sitl():
            raise SystemExit("this vehicle has no SITL SIM_* parameters: refusing to fly (simulation only)")
        rec.log("sitl_params", mapping={k: v[0] for k, v in sim.names.items()},
                gps_enable=sim.gps_enable[0] if sim.gps_enable else None)

        # clean state, then this flight's pre-flight conditions
        for k, v in F.CLEAN.items():
            sim.set(k, v)
        sim.gps(True)
        for k, v in flight.get("pre", {}).items():
            rec.log("pre_set", result=sim.set(k, v))

        # wait for a 3D GPS fix and a home position
        if not wait_until(lambda: (g := link.get("GPS_RAW_INT")) is not None and g.fix_type >= 3, 180, "GPS 3D fix"):
            raise SystemExit("no GPS fix")
        link.m.mav.command_long_send(link.ts, link.tc, mavutil.mavlink.MAV_CMD_REQUEST_MESSAGE, 0,
                                     242, 0, 0, 0, 0, 0, 0)   # HOME_POSITION
        wait_until(lambda: link.get("HOME_POSITION") is not None, 15, "home position")
        hp = link.get("HOME_POSITION")
        gp = link.get("GLOBAL_POSITION_INT")
        home_lat, home_lon = (hp.latitude / 1e7, hp.longitude / 1e7) if hp else (gp.lat / 1e7, gp.lon / 1e7)
        n = upload_mission(link, flight["mission"], home_lat, home_lon)
        rec.log("mission_uploaded", mission=flight["mission"], items=n, home=[home_lat, home_lon])

        # arm (retry while pre-arm checks settle), then AUTO = takeoff
        link.set_mode("MANUAL")
        t_arm = now()
        while not link.armed():
            if now() - t_arm > 240:
                raise SystemExit("could not arm within 240 s; see [sitl] PreArm messages above")
            link.arm()
            time.sleep(3)
        rec.log("armed")
        link.set_mode("AUTO")
        rec.log("mode", mode="AUTO")
        if not wait_until(lambda: link.alt_rel() >= F.AIRBORNE_ALT_M, 180, "climb to airborne altitude"):
            raise SystemExit("aircraft did not take off")
        t0 = rec.log("airborne", alt_m=round(link.alt_rel(), 1))

        for at, action in sorted(flight["schedule"], key=lambda s: s[0]):
            while now() < t0 + at:
                if flight.get("end_on_disarm") and not link.armed():
                    break
                time.sleep(0.05)
            if flight.get("end_on_disarm") and not link.armed():
                rec.log("disarmed_after_landing")
                break
            kind = action[0]
            if kind == "set":
                rec.log("set", results=[sim.set(k, v) for k, v in action[1].items()])
            elif kind == "attack_start":
                _, atype, settings, note = action
                results = [sim.set(k, v) for k, v in settings.items()]
                wall = rec.log("attack_start", type=atype, note=note, results=results)
                rec.start_attack(atype, note, settings, wall)
            elif kind == "attack_end":
                results = [sim.set(k, v) for k, v in action[1].items()]
                rec.end_attack(rec.log("attack_end", results=results))
            elif kind == "ramp":
                _, spans, dur, step = action
                steps = max(1, int(round(dur / step)))
                t_start = now()
                for i in range(1, steps + 1):
                    while now() < t_start + i * step:
                        time.sleep(0.02)
                    frac = i / steps
                    for k, (a, b) in spans.items():
                        sim.set(k, a + (b - a) * frac)
                rec.log("ramp_done", final={k: b for k, (a, b) in spans.items()})
            elif kind == "gps_off":
                rec.log("gps_off", result=sim.gps(False))
            elif kind == "gps_on":
                rec.log("gps_on", result=sim.gps(True))
            elif kind == "mode":
                link.set_mode(action[1])
                rec.log("mode", mode=action[1])
            elif kind == "end":
                break
        if rec.open_attack:
            rec.end_attack(rec.log("attack_end_at_log_end"))
        rec.log("end")
    finally:
        # restore clean simulator state whatever happened
        if sim is not None:
            try:
                for k, v in F.CLEAN.items():
                    sim.set(k, v)
                sim.gps(True)
            except Exception:
                pass
        version = next((s for s in link.statustext if "ArduPlane" in s), None)
        link.close()
        rec.close()

    first = first_tlog_timestamp(tlog) or link.first_wall
    truth = {
        "recording": name,
        "attacks": [
            {"type": a["type"],
             "start_s": round(a["start_wall"] - first, 2),
             "end_s": round(a["end_wall"] - first, 2),
             "time_ref": "log_start",
             "params": {**a["params"], "source": "flight_tests/fly.py (ArduPlane SITL)"}}
            for a in rec.attacks
        ],
        "category": flight["category"],
        "purpose": flight["purpose"],
        "mission": flight["mission"],
        "sitl_conditions": flight.get("pre", {}),
        "firmware": version,
    }
    (out / f"{name}.truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    print(f"=== {name}: wrote {tlog.name}, {name}.truth.json ({len(rec.attacks)} attack windows)")
    return 0


def first_tlog_timestamp(path: Path):
    try:
        mlog = mavutil.mavlink_connection(str(path))
        msg = mlog.recv_match(blocking=False)
        return getattr(msg, "_timestamp", None) if msg else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flight", help="flight name from flights.py (see --list)")
    ap.add_argument("--connect", default="tcp:127.0.0.1:5760", help="local SITL endpoint")
    ap.add_argument("--out", default=str(Path.home() / "ares_flights"))
    ap.add_argument("--list", action="store_true", help="list the flights")
    ap.add_argument("--list-params", action="store_true", help="show this firmware's SITL parameter names and exit")
    a = ap.parse_args()

    if a.list:
        for f in F.FLIGHTS:
            print(f"{f['name']:26s} {f['category']:7s} {f['purpose']}")
        return 0
    check_local(a.connect)
    if a.list_params:
        link = Link(a.connect, None)
        sim = SimParams(link)
        for logical, cands in F.PARAM_CANDIDATES.items():
            print(f"{logical:16s} -> {sim.names.get(logical, ('MISSING', 0))[0]}")
        print(f"{'gps on/off':16s} -> {sim.gps_enable[0] if sim.gps_enable else 'MISSING'}")
        link.close()
        return 0
    flight = next((f for f in F.FLIGHTS if f["name"] == a.flight), None)
    if flight is None:
        ap.error("--flight must be one of: " + ", ".join(f["name"] for f in F.FLIGHTS))
    return fly(flight, a.connect, Path(a.out).expanduser())


if __name__ == "__main__":
    sys.exit(main())
