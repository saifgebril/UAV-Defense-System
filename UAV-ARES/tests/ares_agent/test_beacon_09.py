"""Agent judges the ground link only from the ground beacon when one is configured."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import ardupilotmega as m  # noqa: E402

from ares_agent import Agent, ConfigError, load_config  # noqa: E402
from ares_agent.beacon import BeaconListener  # noqa: E402
from ares_agent.log import EventLog  # noqa: E402
from test_agent import FakeLink, Sim, StubDet  # noqa: E402


class FakeBeaconConn:
    def __init__(self):
        self.queue = []

    def recv_match(self, blocking=False):
        return self.queue.pop(0) if self.queue else None

    def close(self):
        pass


def _gcs_hb(sysid=254, typ=6):
    msg = m.MAVLink_heartbeat_message(typ, 8, 0, 0, 4, 3)
    msg.get_srcSystem = lambda: sysid
    return msg


class BeaconSim(Sim):
    def __init__(self, tmp_path, sysid=254):
        super().__init__(tmp_path)
        self.conn = FakeBeaconConn()
        self.listener = BeaconListener(sysid=sysid, connection=self.conn)
        self.agent = Agent(self.cfg, self.link, self.det, EventLog(None), clock=lambda: self.t, beacon=self.listener)
        self.agent.cfg.link.force_file = str(tmp_path / "lost")

    def beat(self, **kw):
        self.conn.queue.append(_gcs_hb(**kw))


def test_beacon_present_means_link_ok(tmp_path):
    s = BeaconSim(tmp_path)
    for _ in range(8):
        s.beat()
        s.step()
    assert not s.agent.link_lost and s.agent.status(s.t)["beacon_age_s"] == 0.0


def test_beacon_stops_means_link_lost_even_with_mavproxy_gcs_heartbeats(tmp_path):
    s = BeaconSim(tmp_path)
    for _ in range(3):
        s.beat()
        s.step()
    for _ in range(8):                                        # MAVProxy's own GCS heartbeat keeps arriving on the main link
        s.hb(gcs=True)
        s.step()
    assert s.agent.link_lost and "link_lost" in s.agent.log.kinds()
    assert s.link.sent == ["RTL"]
    s.beat()
    s.step()
    assert not s.agent.link_lost


def test_beacon_with_wrong_sysid_or_type_is_ignored(tmp_path):
    s = BeaconSim(tmp_path)
    s.cfg.link.require_seen_first = False
    for _ in range(8):
        s.beat(sysid=1)
        s.beat(typ=2)
        s.hb(gcs=True)
        s.step()
    assert s.listener.last_t is None and s.agent.link_lost


def test_never_seen_beacon_respects_require_seen_first(tmp_path):
    s = BeaconSim(tmp_path)
    s.step(n=10)
    assert not s.agent.link_lost                              # require_seen_first is true by default


def test_no_beacon_configured_keeps_old_behaviour(tmp_path):
    s = Sim(tmp_path)
    assert s.agent.beacon is None
    s.hb(gcs=True)
    s.step(n=3)
    assert not s.agent.link_lost
    s.step(10)
    assert s.agent.link_lost


def test_beacon_config_defaults_and_validation():
    c = load_config(None)
    assert c.link.beacon_endpoint is None and c.link.beacon_sysid == 254
    shipped = load_config(str(ROOT / "configs" / "agent.yaml"))
    assert shipped.link.beacon_endpoint == "udpin:0.0.0.0:14555" and shipped.link.beacon_sysid == 254
    with pytest.raises(ConfigError):
        load_config(None, link={"beacon_sysid": 0})
    with pytest.raises(ConfigError):
        load_config(None, link={"beacon_endpoint": ""})


def test_listener_poll_is_non_blocking_and_receive_only():
    conn = FakeBeaconConn()
    conn.queue.extend([_gcs_hb(), _gcs_hb()])
    ln = BeaconListener(connection=conn)
    assert ln.poll(5.0) == 5.0 and conn.queue == []
    assert ln.poll(6.0) == 5.0                                # nothing new: last beacon time stays
    assert not hasattr(conn, "mav")