"""Ground liveness beacon (src/ares_backend/beacon.py): a HEARTBEAT and nothing else."""
from __future__ import annotations

import time

import pytest

pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import common as mav  # noqa: E402

from ares_backend.beacon import GroundBeacon  # noqa: E402
from ares_backend.config import BeaconConfig, ConfigError, build_config  # noqa: E402
from conftest import make_pipeline  # noqa: E402


class RecordingMav:
    def __init__(self):
        self.calls = []

    def heartbeat_send(self, *args):
        self.calls.append(("heartbeat_send", args))

    def __getattr__(self, name):
        def other(*a, **k):
            self.calls.append((name, a))
        return other


class FakeConn:
    def __init__(self):
        self.mav = RecordingMav()
        self.closed = False

    def close(self):
        self.closed = True


CFG = BeaconConfig(enabled=True, target="udpout:127.0.0.1:14555", sysid=254, interval_s=0.02)


def test_beacon_sends_only_a_gcs_heartbeat():
    conn = FakeConn()
    beacon = GroundBeacon(CFG, connect=lambda cfg: conn)
    beacon.send_once()
    beacon.send_once()
    assert conn.mav.calls == [("heartbeat_send", (mav.MAV_TYPE_GCS, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE))] * 2
    assert beacon.sent == 2


def test_beacon_thread_sends_and_stops():
    conn = FakeConn()
    beacon = GroundBeacon(CFG, connect=lambda cfg: conn)
    beacon.start()
    deadline = time.time() + 2
    while beacon.sent < 3 and time.time() < deadline:
        time.sleep(0.01)
    beacon.stop()
    assert beacon.sent >= 3 and conn.closed
    assert {name for name, _ in conn.mav.calls} == {"heartbeat_send"}


def test_send_error_does_not_crash_and_is_reported():
    def broken(cfg):
        raise OSError("network down")

    beacon = GroundBeacon(CFG, connect=broken)
    beacon.start()
    deadline = time.time() + 2
    while beacon.last_error is None and time.time() < deadline:
        time.sleep(0.01)
    assert beacon._thread.is_alive()
    beacon.stop()
    assert "network down" in beacon.last_error and beacon.sent == 0


def test_disabled_beacon_starts_no_thread():
    beacon = GroundBeacon(BeaconConfig(), connect=lambda cfg: FakeConn())
    beacon.start()
    assert beacon._thread is None and beacon.status()["enabled"] is False


def test_backend_status_shows_beacon(config):
    pipe = make_pipeline(config)
    assert pipe.status()["beacon"] == {"enabled": False, "target": None, "sent": 0, "last_error": None}
    pipe.beacon = GroundBeacon(CFG, connect=lambda cfg: FakeConn())
    pipe.start()
    try:
        deadline = time.time() + 2
        while pipe.beacon.sent < 1 and time.time() < deadline:
            time.sleep(0.01)
        st = pipe.status()["beacon"]
        assert st["enabled"] is True and st["target"] == CFG.target and st["sent"] >= 1
    finally:
        pipe.stop()


def test_beacon_config_defaults_and_validation(tmp_path):
    base = {"feed_dir": "logs"}
    assert build_config(base, tmp_path).beacon == BeaconConfig()
    cfg = build_config({**base, "beacon": {"enabled": True, "target": "udpout:10.0.0.2:14555", "sysid": 200, "interval_s": 2}}, tmp_path)
    assert cfg.beacon.sysid == 200 and cfg.beacon.interval_s == 2.0
    for bad in ({"enabled": True}, {"enabled": True, "target": "udpin:0.0.0.0:1"}, {"sysid": 0}, {"interval_s": 0}, {"nope": 1}):
        with pytest.raises(ConfigError):
            build_config({**base, "beacon": bad}, tmp_path)