"""The onboard agent: detect locally, notice a lost ground link, choose a safe mode, log everything.

It does not call the backend. It runs the same rule detector and ML model directly on the MAVLink stream,
because the situation it exists for is a lost ground link.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set

from .actuator import Actuator
from .config import AgentConfig
from .detectors import Detectors
from .log import EventLog
from .policy import Decision, Situation, decide
from .telemetry import RecordBuilder

ML_RULE = "ML_ANOMALY"


class AttackTracker:
    """'GPS under attack' = a GPS rule is open, or the ML alert stayed open ml_confirm_s; then latched latch_s."""

    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.rules_open: Set[str] = set()
        self.ml_since: Optional[float] = None
        self.latched_until = float("-inf")
        self.sources: Set[str] = set()

    def on_alert(self, source: str, rule: str, state: str, now: float) -> None:
        if source == "ares_ml":
            if state in ("TRIGGERED", "ACTIVE") and self.ml_since is None:
                self.ml_since = now
            elif state == "RESOLVED":
                self.ml_since = None
        elif rule in self.cfg.rules:
            if state in ("TRIGGERED", "ACTIVE"):
                self.rules_open.add(rule)
            elif state == "RESOLVED":
                self.rules_open.discard(rule)

    def evaluate(self, now: float) -> bool:
        ml_ok = self.ml_since is not None and now - self.ml_since >= self.cfg.ml_confirm_s
        self.sources = set(self.rules_open) | ({ML_RULE} if ml_ok else set())
        if self.sources:
            self.latched_until = max(self.latched_until, now + self.cfg.latch_s)
        return bool(self.sources) or now < self.latched_until


class Agent:
    def __init__(self, cfg: AgentConfig, link, detectors: Optional[Detectors] = None, log: Optional[EventLog] = None,
                 clock: Callable[[], float] = time.time, beacon=None) -> None:
        self.cfg, self.link, self.clock = cfg, link, clock
        self.beacon = beacon                    # a BeaconListener (or anything with poll(now)); None = judge the link from MAVProxy's GCS heartbeats
        self.beacon_last: Optional[float] = None
        self.log = log if log is not None else EventLog(cfg.path(cfg.log_dir))
        self.detectors = detectors if detectors is not None else Detectors.load(cfg)
        self.builder = RecordBuilder()
        self.attack = AttackTracker(cfg.attack)
        self.actuator = Actuator(link, cfg.safety, cfg.dry_run, self.log)
        self.link_lost = False
        self.attack_active = False
        self._attack_link_ok_logged = False
        self.alt_rel = 0.0
        self.last_record_t: Optional[float] = None
        self.detection_healthy = True
        self.t_first: Optional[float] = None
        self._last_status = float("-inf")
        self.started = False

    # ------------------------------------------------------------------ lifecycle
    def start(self, now: Optional[float] = None) -> None:
        now = self.clock() if now is None else now
        self.started = True
        self.log.emit("started", now, endpoint=self.cfg.endpoint, dry_run=self.cfg.dry_run, allowed_modes=self.cfg.safety.allowed_modes,
                      attack_mode=self.cfg.policy.attack_mode, clean_link_lost_mode=self.cfg.policy.clean_link_lost_mode,
                      detectors=self.detectors.status())
        for n in self.detectors.notes:
            self.log.emit("warning", now, message=n)

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        if not self.started:
            self.start()
        while not stop():
            msg = self.link.recv(0.2)
            now = self.clock()
            if msg is None:
                self.tick(now)
            else:
                self.feed(msg, now)

    # ------------------------------------------------------------------ inputs
    def feed(self, msg, now: float) -> None:
        if not self.started:
            self.start(now)
        if self.t_first is None:
            self.t_first = now
        record = self.builder.update(msg, now)
        if msg.get_type() == "HEARTBEAT" and self.builder.last_aircraft_hb == now:
            self.actuator.on_mode_seen(self.builder.state["flight_mode"], now)
        if record is not None:
            self.last_record_t = now
            self.alt_rel = float(record.get("alt_relative") or 0.0)
            for source, rule, state in self.detectors.process(record):
                self.attack.on_alert(source, rule, state, now)
                if state in ("TRIGGERED", "RESOLVED"):
                    self.log.emit("detector_alert", now, source=source, rule_id=rule, state=state,
                                  flight_time_s=record.get("relative_time_sec"))
        self.tick(now)

    # ------------------------------------------------------------------ timers + decisions
    def _link_lost(self, now: float) -> bool:
        lc, b = self.cfg.link, self.builder
        if lc.force_file and self.cfg.path(lc.force_file).exists():
            return True
        if self.beacon is not None:
            if self.beacon_last is not None:
                return now - self.beacon_last > lc.gcs_heartbeat_timeout_s
            return not lc.require_seen_first and self.t_first is not None and now - self.t_first > lc.gcs_heartbeat_timeout_s
        if b.last_gcs_hb is not None:
            return now - b.last_gcs_hb > lc.gcs_heartbeat_timeout_s
        if not lc.require_seen_first and self.t_first is not None:
            return now - self.t_first > lc.gcs_heartbeat_timeout_s
        return False

    def tick(self, now: float) -> None:
        b = self.builder
        if self.beacon is not None:
            seen = self.beacon.poll(now)
            if seen is not None:
                self.beacon_last = seen
        lost = self._link_lost(now)
        if lost != self.link_lost:
            self.link_lost = lost
            if lost:
                since = b.last_gcs_hb if self.beacon is None else self.beacon_last
                self.log.emit("link_lost", now, last_gcs_heartbeat_age_s=None if since is None else round(now - since, 2),
                              forced=bool(self.cfg.link.force_file and self.cfg.path(self.cfg.link.force_file).exists()))
            else:
                self.log.emit("link_restored", now, note="the agent does not undo its own mode change; the operator decides")

        healthy = self.detectors.healthy
        if healthy != self.detection_healthy:
            self.detection_healthy = healthy
            self.log.emit("detection_restored" if healthy else "detection_degraded", now, detectors=self.detectors.status(),
                          note=None if healthy else "detectors keep failing: GPS trust is unknown, treated as suspect")
        if not b.state["is_armed"]:
            self.attack.latched_until = float("-inf")
            self.attack.ml_since = None
        active = self.attack.evaluate(now) or not healthy
        if active != self.attack_active:
            self.attack_active = active
            self._attack_link_ok_logged = False
            sources = sorted(self.attack.sources | (set() if healthy else {"DETECTION_DEGRADED"}))
            self.log.emit("attack_suspected" if active else "attack_cleared", now, sources=sources)

        mode = b.state["flight_mode"]
        max_age = self.cfg.safety.max_telemetry_age_s
        fresh = (b.last_aircraft_hb is not None and now - b.last_aircraft_hb <= max_age
                 and self.last_record_t is not None and now - self.last_record_t <= max_age)
        sit = Situation(armed=bool(b.state["is_armed"]), airborne=self.alt_rel >= self.cfg.safety.min_airborne_alt_m, mode=mode,
                        link_lost=self.link_lost, attack_active=self.attack_active, telemetry_fresh=fresh)
        d = decide(sit, self.cfg.policy)
        if d is not None:
            self.actuator.request(d, now, mode)
        elif self.attack_active and not self.link_lost and not self._attack_link_ok_logged:
            self._attack_link_ok_logged = True
            self.log.emit("attack_link_ok", now, note="GPS looks attacked but the ground link is up: reporting only, the operator decides",
                          sources=sorted(self.attack.sources))
        self.actuator.check_confirmation(now)
        if now - self._last_status >= 2.0:
            self._last_status = now
            self.log.write_status(self.status(now))

    def status(self, now: Optional[float] = None) -> Dict[str, Any]:
        b = self.builder
        return {"schema": "ares.agent.status/1", "t": now, "mode": b.state["flight_mode"], "armed": b.state["is_armed"],
                "alt_rel_m": self.alt_rel, "link_lost": self.link_lost, "beacon_age_s": None if self.beacon_last is None or now is None else round(now - self.beacon_last, 2), "attack_active": self.attack_active,
                "attack_sources": sorted(self.attack.sources), "actions": self.actuator.actions, "dry_run": self.cfg.dry_run,
                "records": b.records, "detectors": self.detectors.status(), "detection_healthy": self.detection_healthy,
                "log_write_errors": self.log.write_errors,
                "attack_latched_until": self.attack.latched_until if self.attack.latched_until > (self.clock() if now is None else now) else None,
                "last_decision": next((e for e in reversed(self.log.events) if e["event"] == "decision"), None)}
