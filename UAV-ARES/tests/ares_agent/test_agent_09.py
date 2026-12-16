"""Branch 09: agent fixes from the external review triage (GPT-02/03/05/06/07/08/20, GEM-12)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import ardupilotmega as m  # noqa: E402

from ares_agent import Situation, decide, load_config  # noqa: E402
from ares_agent.actuator import Actuator  # noqa: E402
from ares_agent.detectors import Detectors  # noqa: E402
from ares_agent.log import EventLog  # noqa: E402
from ares_agent.policy import Decision  # noqa: E402
from ares_agent.telemetry import RecordBuilder  # noqa: E402
from test_agent import FakeLink, Sim  # noqa: E402


class Boom:
    def __init__(self):
        self.fail = False

    def process_frame(self, rec):
        if self.fail:
            raise RuntimeError("detector broke")
        return []


def test_stale_position_record_blocks_action_even_with_fresh_heartbeat(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.step(n=3)
    s.det.pending = [("ares_detector", "R6_DRIFT", "TRIGGERED")]
    s.step(n=2)
    for _ in range(4):                                        # heartbeats only: no position for 4 s (> max age 3 s)
        s.t += 1
        s.hb(gcs=True)
        s.hb()
    s.flag.touch()
    s.t += 1
    s.hb()
    assert s.link.sent == []
    s.step(n=1)                                               # a position record arrives again
    assert s.link.sent == ["CIRCLE"]


def test_no_position_record_yet_is_not_fresh(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.flag.touch()
    s.t += 1
    s.hb()
    assert s.agent.last_record_t is None and s.link.sent == []


def test_failing_detectors_are_treated_as_gps_suspect_and_circle(tmp_path):
    s = Sim(tmp_path)
    boom = Boom()
    s.agent.detectors = Detectors(rules=boom)
    def up(n):
        for _ in range(n):
            s.hb(gcs=True)
            s.step()

    up(3)
    assert s.agent.status()["detection_healthy"] is True
    boom.fail = True
    up(3)
    kinds = s.agent.log.kinds()
    assert "detection_degraded" in kinds and s.agent.attack_active
    assert s.agent.status()["detectors"]["detection_healthy"] is False
    s.flag.touch()
    s.step(n=2)
    assert s.link.sent == ["CIRCLE"]                          # not a GPS-navigated RTL
    boom.fail = False
    s.step(n=1)
    assert "detection_restored" in s.agent.log.kinds()
    assert s.agent.status()["detection_healthy"] is True and not s.agent.attack_active


def test_one_or_two_detector_errors_do_not_degrade():
    boom = Boom()
    d = Detectors(rules=boom)
    boom.fail = True
    d.process({})
    d.process({})
    assert d.healthy
    boom.fail = False
    d.process({})
    boom.fail = True
    d.process({})
    d.process({})
    assert d.healthy                                          # the success reset the counter
    d.process({})
    assert not d.healthy


def test_loiter_is_not_equivalent_to_circle():
    cfg = load_config(None).policy
    sit = Situation(armed=True, airborne=True, mode="LOITER", link_lost=True, attack_active=True)
    d = decide(sit, cfg)
    assert d is not None and d.mode == "CIRCLE"
    sit.mode = "CIRCLE"
    assert decide(sit, cfg) is None
    assert "without navigating" in d.reason and "hold position" not in d.reason


def test_log_write_errors_are_counted_not_raised(tmp_path):
    log = EventLog(tmp_path / "logs")
    log._fh.close()
    ev = log.emit("x", 1.0)
    assert ev in log.events and log.write_errors == 1
    blocker = tmp_path / "file"
    blocker.write_text("x")
    log.dir = blocker / "sub"
    log.write_status({"a": 1})
    assert log.write_errors == 2


def test_agent_status_exposes_log_write_errors_and_latch(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.step(n=3)
    assert s.agent.status()["log_write_errors"] == 0
    assert s.agent.status(s.t)["attack_latched_until"] is None
    s.det.pending = [("ares_detector", "R6_DRIFT", "TRIGGERED")]
    s.step(n=1)
    s.det.pending = [("ares_detector", "R6_DRIFT", "RESOLVED")]
    s.step(n=1)
    assert s.agent.status(s.t)["attack_latched_until"] is not None
    s.armed = False
    s.step(n=1)
    assert s.agent.status(s.t)["attack_latched_until"] is None
    assert not s.agent.attack_active


def test_late_mode_confirmation_is_not_accepted():
    cfg = load_config(None)
    log = EventLog(None)
    act = Actuator(FakeLink(), cfg.safety, False, log)
    act.request(Decision("CIRCLE", "x", "y"), 0.0, "AUTO")
    act.on_mode_seen("CIRCLE", cfg.safety.confirm_timeout_s + 1.0)
    assert act.pending is None
    assert "mode_change_confirmed" not in log.kinds()
    assert log.find("mode_change_unconfirmed")[0]["late"] is True


def test_in_time_mode_confirmation_still_works():
    cfg = load_config(None)
    log = EventLog(None)
    act = Actuator(FakeLink(), cfg.safety, False, log)
    act.request(Decision("CIRCLE", "x", "y"), 0.0, "AUTO")
    act.on_mode_seen("CIRCLE", 1.0)
    assert "mode_change_confirmed" in log.kinds() and act.pending is None


def test_mavlink_unknown_sentinels_become_none():
    b = RecordBuilder()
    b.update(m.MAVLink_gps_raw_int_message(0, 3, 300000000, 300000000, 100000, 65535, 65535, 65535, 65535, 255), 1.0)
    rec = b.update(m.MAVLink_global_position_int_message(0, 300000000, 300000000, 100000, 50000, 1500, 0, 0, 65535), 1.0)
    for key in ("satellites_visible", "eph", "epv", "raw_vel", "raw_cog", "heading"):
        assert rec[key] is None, key
    b2 = RecordBuilder()
    b2.update(m.MAVLink_gps_raw_int_message(0, 3, 300000000, 300000000, 100000, 120, 150, 2200, 9000, 10), 1.0)
    rec = b2.update(m.MAVLink_global_position_int_message(0, 300000000, 300000000, 100000, 50000, 1500, 0, 0, 18000), 1.0)
    assert (rec["satellites_visible"], rec["eph"], rec["epv"], rec["raw_vel"], rec["raw_cog"], rec["heading"]) == \
           (10, 1.2, 1.5, 22.0, 90.0, 180.0)