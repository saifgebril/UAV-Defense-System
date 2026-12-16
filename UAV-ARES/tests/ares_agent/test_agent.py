import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import ardupilotmega as m  # noqa: E402

from ares_agent import Agent, ConfigError, Decision, Situation, decide, load_config  # noqa: E402
from ares_agent.actuator import Actuator  # noqa: E402
from ares_agent.config import endpoint_is_local  # noqa: E402
from ares_agent.log import EventLog  # noqa: E402


class FakeLink:
    def __init__(self):
        self.sent = []

    def set_mode(self, name):
        self.sent.append(name)


class StubDet:
    """Replaces the rule + ML detectors: raises one scripted alert."""
    def __init__(self):
        self.pending = []
        self.rules = self.ml = None
        self.healthy = True
        self.notes = []

    def process(self, rec):
        out, self.pending = self.pending, []
        return out

    def status(self):
        return {"stub": True}


class Sim:
    def __init__(self, tmp_path, **ov):
        ov.setdefault("dry_run", False)
        self.cfg = load_config(None, log_dir=str(tmp_path), **ov)
        self.cfg.link.force_file = str(tmp_path / "lost")
        self.link, self.det, self.t = FakeLink(), StubDet(), 1000.0
        self.agent = Agent(self.cfg, self.link, self.det, EventLog(None), clock=lambda: self.t)
        self.flag = tmp_path / "lost"
        self.mode, self.armed = 11 if False else 10, True

    def hb(self, gcs=False):
        if gcs:
            msg = m.MAVLink_heartbeat_message(6, 8, 0, 0, 4, 3)
        else:
            msg = m.MAVLink_heartbeat_message(1, 3, 129 if self.armed else 1, self.mode, 4, 3)
        self.agent.feed(msg, self.t)

    def frame(self, alt=100.0):
        a = self.agent
        a.feed(m.MAVLink_gps_raw_int_message(0, 3, 300000000, 300000000, 100000, 100, 100, 1500, 0, 10), self.t)
        a.feed(m.MAVLink_global_position_int_message(0, 300000000, 300000000, 100000, int(alt * 1000), 1500, 0, 0, 0), self.t)

    def step(self, s=1.0, n=1):
        for _ in range(n):
            self.t += s
            self.hb()
            self.frame()


def test_spoof_plus_link_cut_gives_circle_not_rtl(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.step(n=3)
    s.det.pending = [("ares_detector", "R6_DRIFT", "TRIGGERED")]
    s.step(n=2)
    assert s.link.sent == []                                  # attack but link OK: report only
    assert "attack_link_ok" in s.agent.log.kinds()
    s.flag.touch()
    s.step(n=2)
    assert s.link.sent == ["CIRCLE"]


def test_clean_link_loss_gives_rtl_and_not_when_already_rtl(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.step(n=3)
    s.flag.touch()
    s.step(n=2)
    assert s.link.sent == ["RTL"]
    s.mode = 11
    s.step(30, n=2)
    assert s.link.sent == ["RTL"]


def test_attack_overrides_autopilot_rtl(tmp_path):
    s = Sim(tmp_path)
    s.mode = 11
    s.hb(gcs=True)
    s.step(n=3)
    s.det.pending = [("ares_detector", "R5_GPS_EKF_DIV", "TRIGGERED")]
    s.flag.touch()
    s.step(n=2)
    assert s.link.sent == ["CIRCLE"]


def test_ml_alert_needs_confirmation_time(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.step(n=3)
    s.flag.touch()
    s.det.pending = [("ares_ml", "ML_ANOMALY", "TRIGGERED")]
    s.step(n=1)
    assert "RTL" in s.link.sent or s.link.sent == []         # not yet confirmed as an attack
    assert not s.agent.attack_active
    s.step(n=4)
    assert s.agent.attack_active


def test_on_ground_or_disarmed_does_nothing(tmp_path):
    s = Sim(tmp_path)
    s.hb(gcs=True)
    s.flag.touch()
    for _ in range(3):
        s.t += 1
        s.hb()
        s.frame(alt=0.0)
    assert s.link.sent == []
    s.armed = False
    s.step(n=3)
    assert s.link.sent == []


def test_dry_run_sends_nothing_but_logs(tmp_path):
    s = Sim(tmp_path, dry_run=True)
    s.hb(gcs=True)
    s.step(n=3)
    s.flag.touch()
    s.step(n=2)
    assert s.link.sent == []
    assert s.agent.log.find("decision")[0]["outcome"] == "dry_run"


def test_max_actions_and_cooldown(tmp_path):
    cfg = load_config(None)
    log = EventLog(None)
    link = FakeLink()
    act = Actuator(link, cfg.safety, False, log)
    d = Decision("CIRCLE", "x", "y")
    assert act.request(d, 0.0, "AUTO") == "sent"
    assert act.request(d, 1.0, "AUTO") == "blocked"           # cooldown
    assert act.request(d, 20.0, "AUTO") == "sent"
    assert act.request(d, 40.0, "AUTO") == "sent"
    assert act.request(d, 60.0, "AUTO") == "blocked"          # max_actions=3


def test_mode_not_allowed_is_blocked():
    cfg = load_config(None)
    link = FakeLink()
    act = Actuator(link, cfg.safety, False, EventLog(None))
    assert act.request(Decision("GUIDED", "x", "y"), 0.0, "AUTO") == "blocked"
    assert act.request(Decision("MANUAL", "x", "y"), 0.0, "AUTO") == "blocked"
    assert link.sent == []


def test_config_rejects_bad_values():
    with pytest.raises(ConfigError):
        load_config(None, sitl_only=False)
    with pytest.raises(ConfigError):
        load_config(None, bogus_key=1)
    with pytest.raises(ConfigError):
        from ares_agent.config import AgentConfig, _build, validate
        validate(_build(AgentConfig, {"safety": {"allowed_modes": ["GUIDED"]}}, ""))


def test_endpoint_guard():
    assert endpoint_is_local("udpin:127.0.0.1:14553")
    assert endpoint_is_local("tcp:192.168.1.20:5760")
    assert not endpoint_is_local("udpout:8.8.8.8:14550")
    assert not endpoint_is_local("/dev/ttyUSB0")


def test_policy_pure():
    cfg = load_config(None).policy
    base = dict(armed=True, airborne=True, mode="AUTO")
    assert decide(Situation(link_lost=False, attack_active=True, **base), cfg) is None
    assert decide(Situation(link_lost=True, attack_active=True, **base), cfg).mode == "CIRCLE"
    assert decide(Situation(link_lost=True, attack_active=False, **base), cfg).mode == "RTL"


def test_only_link_py_sends_anything():
    bad = re.compile(r"command_long_send|set_mode_send|mav\.\w+_send|\.set_mode\(|param_set|arm_send|mission")
    for f in (ROOT / "src" / "ares_agent").glob("*.py"):
        text = f.read_text()
        hits = bad.findall(text)
        if f.name == "link.py":
            continue
        if f.name == "actuator.py":
            assert hits == [".set_mode("], hits               # the one call, through the link
        else:
            assert not hits, (f.name, hits)


# ---- shared model file (ml.model_file) ----
NORMAL_CSV = ROOT / "vendor/ares_anomaly_detector/data/processed/normal_flight_01.csv"


def _cfg(tmp_path, **ml):
    from ares_agent.config import AgentConfig, MLConfig, validate
    c = AgentConfig(log_dir=str(tmp_path), detector_src="does/not/exist", ml=MLConfig(**ml))
    return validate(c)


def test_model_file_is_loaded_and_training_is_skipped(tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    pytest.importorskip("joblib")
    from ares_ml.model import detector_from_csv, save_model
    import ares_ml.model as mm
    from ares_agent.detectors import Detectors
    bundle = detector_from_csv(str(NORMAL_CSV)).b
    f = tmp_path / "shared.joblib"
    save_model(bundle, str(f))
    monkeypatch.setattr(mm, "detector_from_csv", lambda *a, **k: pytest.fail("agent trained instead of loading the file"))
    d = Detectors.load(_cfg(tmp_path, model_file=str(f), normal_csvs=[]))
    assert d.ml is not None and d.ml.b["warn"] == bundle["warn"]
    assert any("ML loaded from" in n and "sha256" in n for n in d.status()["notes"])


def test_missing_model_file_means_no_ml_not_silent_training(tmp_path, monkeypatch):
    import ares_ml.model as mm
    from ares_agent.detectors import Detectors
    monkeypatch.setattr(mm, "detector_from_csv", lambda *a, **k: pytest.fail("fell back to training"))
    with pytest.raises(RuntimeError):            # rules also missing here -> nothing loaded -> refuse to start
        Detectors.load(_cfg(tmp_path, model_file=str(tmp_path / "nope.joblib")))


def test_model_file_with_other_features_is_rejected(tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("joblib")
    from ares_ml.model import detector_from_csv, save_model
    from ares_agent.detectors import _ml_from_file
    bundle = dict(detector_from_csv(str(NORMAL_CSV)).b, features=["something_else"])
    f = tmp_path / "old.joblib"
    save_model(bundle, str(f))
    with pytest.raises(ValueError, match="features"):
        _ml_from_file(_cfg(tmp_path, model_file=str(f)))


def test_shipped_agent_yaml_uses_the_shared_model_file():
    c = load_config(str(ROOT / "configs/agent.yaml"))
    assert c.ml.model_file == "models/ares_ml.joblib"
    with pytest.raises(ConfigError):
        load_config(None, ml={"enabled": True, "model_file": None, "normal_csvs": []})
