"""The decision rule. Pure function: easy to read, easy to test, no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .config import PolicyConfig

HOLD_OR_RETURN = ("CIRCLE", "LOITER", "RTL")


@dataclass
class Situation:
    armed: bool
    airborne: bool
    mode: str
    link_lost: bool
    attack_active: bool
    telemetry_fresh: bool = True


@dataclass
class Decision:
    mode: str
    kind: str
    reason: str


def decide(s: Situation, cfg: PolicyConfig) -> Optional[Decision]:
    """Return the mode to request, or None to leave the aircraft alone.

    - ground link lost AND GPS suspect  -> hold position (CIRCLE). A built-in return-to-home would navigate
      with the same GPS that is being attacked.
    - ground link lost, GPS looks fine  -> return home (or nothing, if configured).
    - GPS suspect but link OK           -> do nothing here; the operator on the ground decides.
    """
    if not (s.telemetry_fresh and s.armed and s.airborne):
        return None
    if s.link_lost and s.attack_active:
        target = cfg.attack_mode
        if s.mode == target or (s.mode in ("CIRCLE", "LOITER") and target in ("CIRCLE", "LOITER")):
            return None
        if s.mode == "RTL" and not cfg.override_autopilot_failsafe:
            return None
        return Decision(target, "link_lost_gps_attack",
                        "Ground link lost while the GPS is suspect: hold position instead of navigating on a GPS that may be spoofed")
    if s.link_lost and cfg.clean_link_lost_mode:
        target = cfg.clean_link_lost_mode
        if s.mode in HOLD_OR_RETURN:
            return None
        return Decision(target, "link_lost_clean", "Ground link lost and no sign of GPS attack: return home")
    return None
