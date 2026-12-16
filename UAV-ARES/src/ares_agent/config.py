"""Agent configuration: strict YAML loading, so a typo is an error and not a silently ignored setting."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

ROOT = Path(__file__).resolve().parents[2]            # .../UAV-ARES

# Hard ceiling, in code, not in YAML: the agent can only ever request one of these modes.
PERMITTED_MODES = ("CIRCLE", "RTL", "LOITER", "AUTO")
ML_METHODS = ("knn", "lof", "iforest")


class ConfigError(ValueError):
    pass


@dataclass
class LinkLossConfig:
    gcs_heartbeat_timeout_s: float = 5.0   # no GCS heartbeat for this long = ground link lost
    require_seen_first: bool = True        # only after at least one GCS heartbeat was seen
    force_file: Optional[str] = None       # if this file exists the link counts as lost (demo / test switch)
    beacon_endpoint: Optional[str] = None  # e.g. udpin:0.0.0.0:14555. Set = the link is judged ONLY from the ground beacon
    beacon_sysid: int = 254                # srcSystem of the ground beacon heartbeat


@dataclass
class AttackConfig:
    rules: List[str] = field(default_factory=lambda: ["R1_KINEMATIC", "R3_GPS_HEALTH", "R5_GPS_EKF_DIV", "R6_DRIFT"])
    ml_confirm_s: float = 3.0              # an ML alert must stay open this long to count
    latch_s: float = 300.0                 # keep "GPS under attack" this long after the last evidence
    #   (rule R6 resolves while a held spoof persists, so the agent latches instead of trusting it)


@dataclass
class PolicyConfig:
    attack_mode: str = "CIRCLE"                    # link lost + GPS under attack
    clean_link_lost_mode: Optional[str] = "RTL"    # link lost + GPS trusted (null = leave it to the autopilot)
    override_autopilot_failsafe: bool = True       # replace the autopilot's own RTL when the GPS is suspect


@dataclass
class SafetyConfig:
    allowed_modes: List[str] = field(default_factory=lambda: list(PERMITTED_MODES))
    cooldown_s: float = 15.0
    max_actions: int = 3                   # mode changes per run
    confirm_timeout_s: float = 5.0         # wait this long for the heartbeat to show the new mode
    min_airborne_alt_m: float = 5.0
    max_telemetry_age_s: float = 3.0       # no fresh aircraft telemetry = no action


@dataclass
class MLConfig:
    enabled: bool = True
    method: str = "knn"
    normal_csvs: List[str] = field(default_factory=lambda: ["vendor/ares_anomaly_detector/data/processed/normal_flight_01.csv"])
    # A model saved by `python -m ares_ml.train` (the same file the ground backend loads). When set, it is used
    # and normal_csvs is ignored: no training on the aircraft. A missing/bad file = ML not loaded (rules still run),
    # never a silent fallback to training. joblib = pickle: only load model files this project created.
    model_file: Optional[str] = None


@dataclass
class AgentConfig:
    endpoint: str = "udpin:127.0.0.1:14553"
    source_system: int = 1
    source_component: int = 191            # MAV_COMP_ID_ONBOARD_COMPUTER
    sitl_only: bool = True                 # must stay true: the agent is for the simulator only
    allow_non_local: bool = False          # allow an endpoint that is not loopback / private
    dry_run: bool = True                   # log decisions, send nothing; python -m ares_agent --live turns it off
    log_dir: str = "agent_logs"
    detector_src: str = "vendor/ares_anomaly_detector/src"
    link: LinkLossConfig = field(default_factory=LinkLossConfig)
    attack: AttackConfig = field(default_factory=AttackConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    ml: MLConfig = field(default_factory=MLConfig)

    def path(self, p: str) -> Path:
        q = Path(p).expanduser()
        return q if q.is_absolute() else ROOT / q


_SECTIONS = {"link": LinkLossConfig, "attack": AttackConfig, "policy": PolicyConfig, "safety": SafetyConfig, "ml": MLConfig}


def _build(cls, data: Optional[Dict[str, Any]], where: str):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: expected a mapping, got {type(data).__name__}")
    known = {f.name for f in fields(cls)}
    extra = sorted(set(data) - known)
    if extra:
        raise ConfigError(f"{where}: unknown key(s) {extra}; allowed: {sorted(known)}")
    kwargs = {}
    for k, v in data.items():
        if cls is AgentConfig and k in _SECTIONS:
            kwargs[k] = _build(_SECTIONS[k], v, f"{where}.{k}" if where else k)
        else:
            kwargs[k] = v
    return cls(**kwargs)


def _need(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def validate(c: AgentConfig) -> AgentConfig:
    _need(c.sitl_only is True, "sitl_only must be true: this agent is for the simulator only")
    _need(isinstance(c.dry_run, bool), "dry_run must be true or false")
    _need(isinstance(c.endpoint, str) and c.endpoint.strip(), "endpoint must be a non-empty string")
    for name, v in (("link.gcs_heartbeat_timeout_s", c.link.gcs_heartbeat_timeout_s), ("attack.ml_confirm_s", c.attack.ml_confirm_s),
                    ("attack.latch_s", c.attack.latch_s), ("safety.cooldown_s", c.safety.cooldown_s),
                    ("safety.confirm_timeout_s", c.safety.confirm_timeout_s), ("safety.max_telemetry_age_s", c.safety.max_telemetry_age_s)):
        _need(_num(v) and v > 0, f"{name} must be a number greater than 0")
    _need(isinstance(c.safety.max_actions, int) and not isinstance(c.safety.max_actions, bool) and c.safety.max_actions >= 1,
          "safety.max_actions must be an integer >= 1")
    modes = [str(m).upper() for m in c.safety.allowed_modes]
    bad = [m for m in modes if m not in PERMITTED_MODES]
    _need(modes and not bad, f"safety.allowed_modes may only contain {list(PERMITTED_MODES)} (got {c.safety.allowed_modes})")
    c.safety.allowed_modes = modes
    c.policy.attack_mode = str(c.policy.attack_mode).upper()
    _need(c.policy.attack_mode in modes, f"policy.attack_mode {c.policy.attack_mode} is not in safety.allowed_modes {modes}")
    if c.policy.clean_link_lost_mode is not None:
        c.policy.clean_link_lost_mode = str(c.policy.clean_link_lost_mode).upper()
        _need(c.policy.clean_link_lost_mode in modes,
              f"policy.clean_link_lost_mode {c.policy.clean_link_lost_mode} is not in safety.allowed_modes {modes}")
    _need(c.link.beacon_endpoint is None or (isinstance(c.link.beacon_endpoint, str) and c.link.beacon_endpoint.strip()),
          "link.beacon_endpoint must be a string like udpin:0.0.0.0:14555 or null")
    _need(isinstance(c.link.beacon_sysid, int) and not isinstance(c.link.beacon_sysid, bool) and 1 <= c.link.beacon_sysid <= 255,
          "link.beacon_sysid must be an integer from 1 to 255")
    _need(c.ml.method in ML_METHODS, f"ml.method must be one of {list(ML_METHODS)}")
    _need(c.ml.model_file is None or (isinstance(c.ml.model_file, str) and c.ml.model_file.strip()),
          "ml.model_file must be a path string or null")
    _need(isinstance(c.ml.normal_csvs, list), "ml.normal_csvs must be a list of paths")
    _need(not c.ml.enabled or c.ml.model_file or c.ml.normal_csvs,
          "ml is enabled but neither ml.model_file nor ml.normal_csvs is set")
    _need(isinstance(c.attack.rules, list) and c.attack.rules, "attack.rules must be a non-empty list of rule ids")
    return c


def load_config(path: Optional[str] = None, **overrides) -> AgentConfig:
    """Load and validate. `overrides` are top-level keys (endpoint=..., dry_run=...) that win over the file."""
    data: Dict[str, Any] = {}
    if path:
        text = Path(path).expanduser().read_text(encoding="utf-8")
        data = yaml.safe_load(text) or {}
    for k, v in overrides.items():
        if v is not None:
            data[k] = v
    return validate(_build(AgentConfig, data, ""))


def endpoint_is_local(endpoint: str) -> bool:
    """True for loopback, private-range, link-local or 0.0.0.0 hosts. Serial ports and hostnames are not local."""
    m = re.match(r"^(?:udpin|udpout|udp|tcp|tcpin|udpbcast):([^:]+):(\d+)$", endpoint.strip())
    if not m:
        return False
    host = m.group(1)
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified
