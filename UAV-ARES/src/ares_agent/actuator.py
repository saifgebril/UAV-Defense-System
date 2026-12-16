"""The only place that asks the link to change the flight mode, and the guards around it."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .config import PERMITTED_MODES, SafetyConfig
from .log import EventLog
from .policy import Decision


class Actuator:
    def __init__(self, link, safety: SafetyConfig, dry_run: bool, log: EventLog) -> None:
        self.link, self.safety, self.dry_run, self.log = link, safety, dry_run, log
        self.actions = 0
        self.last_action_t: Optional[float] = None
        self.pending: Optional[Dict[str, Any]] = None       # a mode change waiting for the heartbeat to confirm it
        self._last_block: Dict[str, float] = {}

    def request(self, d: Decision, now: float, current_mode: str) -> str:
        """Try to apply a decision. Returns 'sent', 'dry_run', 'blocked' or 'failed'."""
        mode = d.mode.upper()
        why = None
        if mode not in PERMITTED_MODES or mode not in self.safety.allowed_modes:
            why = "mode_not_allowed"
        elif self.actions >= self.safety.max_actions:
            why = "max_actions_reached"
        elif self.last_action_t is not None and now - self.last_action_t < self.safety.cooldown_s:
            why = "cooldown"
        if why:
            key = f"{mode}:{why}"
            if now - self._last_block.get(key, -1e9) >= 10.0:           # do not flood the log
                self._last_block[key] = now
                self.log.emit("decision", now, mode=mode, kind=d.kind, reason=d.reason, outcome="blocked", blocked_by=why,
                              current_mode=current_mode, dry_run=self.dry_run)
            return "blocked"

        self.last_action_t = now                                         # cooldown also after a failure: no retry flood
        if self.dry_run:
            self.actions += 1
            self.log.emit("decision", now, mode=mode, kind=d.kind, reason=d.reason, outcome="dry_run", sent=False,
                          current_mode=current_mode, dry_run=True)
            return "dry_run"
        try:
            self.link.set_mode(mode)
        except Exception as exc:                                         # a failed send must never crash the agent
            # Nothing reached the aircraft, so it does not use up one of the max_actions (GEM-13, seen live).
            self.log.emit("decision", now, mode=mode, kind=d.kind, reason=d.reason, outcome="failed", sent=False,
                          error=f"{type(exc).__name__}: {exc}", current_mode=current_mode, dry_run=False)
            return "failed"
        self.actions += 1
        self.pending = {"mode": mode, "deadline": now + self.safety.confirm_timeout_s, "since": now}
        self.log.emit("decision", now, mode=mode, kind=d.kind, reason=d.reason, outcome="sent", sent=True,
                      current_mode=current_mode, dry_run=False)
        return "sent"

    def on_mode_seen(self, mode: str, now: float) -> None:
        if self.pending and now > self.pending["deadline"]:
            self.log.emit("mode_change_unconfirmed", now, mode=self.pending["mode"], late=True,
                          note="the heartbeat showed the requested mode only after the confirmation deadline")
            self.pending = None
            return
        if self.pending and mode == self.pending["mode"]:
            self.log.emit("mode_change_confirmed", now, mode=mode, after_s=round(now - self.pending["since"], 2))
            self.pending = None

    def check_confirmation(self, now: float) -> None:
        if self.pending and now > self.pending["deadline"]:
            self.log.emit("mode_change_unconfirmed", now, mode=self.pending["mode"],
                          note="the heartbeat did not show the requested mode in time; the policy may retry after the cooldown")
            self.pending = None
