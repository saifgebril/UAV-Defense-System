"""Live SITL finding (16 Dec): MAVProxy's own GCS heartbeat reached the agent first, pymavlink took it as the target,
and every CIRCLE request failed with "no mode called CIRCLE". Failed sends also used up the 3 allowed actions."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ares_agent.actuator import Actuator  # noqa: E402
from ares_agent.config import SafetyConfig  # noqa: E402
from ares_agent.link import LinkError, MavlinkLink  # noqa: E402
from ares_agent.log import EventLog  # noqa: E402
from ares_agent.policy import Decision  # noqa: E402


class Hb:
    def __init__(self, mav_type, sysid, compid=1):
        self.type, self._s, self._c = mav_type, sysid, compid

    def get_type(self):
        return "HEARTBEAT"

    def get_srcSystem(self):
        return self._s

    def get_srcComponent(self):
        return self._c


class Recorder:
    def __init__(self):
        self.calls = []

    def command_long_send(self, *args):
        self.calls.append(args)


def make_link():
    from pymavlink import mavutil
    link = object.__new__(MavlinkLink)
    link._mavutil, link.target = mavutil, None
    link.master = type("M", (), {})()
    link.master.mav = Recorder()
    return link


def test_mavproxy_gcs_heartbeat_is_not_taken_as_the_target():
    link = make_link()
    link.observe(Hb(6, 255, 190))                    # MAVProxy (GCS) first, as on the real SITL setup
    with pytest.raises(LinkError, match="no aircraft heartbeat"):
        link.set_mode("CIRCLE")
    link.observe(Hb(1, 1, 1))                        # the plane (MAV_TYPE_FIXED_WING)
    link.set_mode("CIRCLE")
    (args,) = link.master.mav.calls
    assert args[0] == 1 and args[1] == 1             # sent to the aircraft, not to sysid 255
    assert args[5] == 1                              # ArduPlane CIRCLE = custom mode 1


def test_first_aircraft_stays_the_target():
    link = make_link()
    link.observe(Hb(1, 1, 1))
    link.observe(Hb(1, 2, 1))
    assert link.target[0] == 1


def _actuator(link, dry_run=False):
    return Actuator(link, SafetyConfig(cooldown_s=15.0, max_actions=3), dry_run, EventLog(None))


def test_failed_send_does_not_use_up_an_action_but_keeps_the_cooldown():
    class Broken:
        def set_mode(self, mode):
            raise LinkError("boom")
    act = _actuator(Broken())
    d = Decision("CIRCLE", "link_lost_gps_attack", "test")
    assert act.request(d, 0.0, "RTL") == "failed" and act.actions == 0
    assert act.request(d, 1.0, "RTL") == "blocked"                 # cooldown still applies
    assert act.request(d, 16.0, "RTL") == "failed" and act.actions == 0


def test_successful_and_dry_run_requests_count():
    class Ok:
        def set_mode(self, mode):
            pass
    act = _actuator(Ok())
    assert act.request(Decision("CIRCLE", "k", "r"), 0.0, "RTL") == "sent" and act.actions == 1
    dry = _actuator(Ok(), dry_run=True)
    assert dry.request(Decision("CIRCLE", "k", "r"), 0.0, "RTL") == "dry_run" and dry.actions == 1
