"""MAVLink connection. The ONLY file in this package that sends anything to the aircraft.

It can send exactly one thing: a flight-mode change, to a mode name that is in the code-level permitted list.
"""
from __future__ import annotations

from typing import Optional

from .config import PERMITTED_MODES, AgentConfig, ConfigError, endpoint_is_local


class LinkError(RuntimeError):
    pass


class MavlinkLink:
    def __init__(self, cfg: AgentConfig) -> None:
        if not cfg.sitl_only:
            raise ConfigError("sitl_only must be true")
        if not cfg.allow_non_local and not endpoint_is_local(cfg.endpoint):
            raise ConfigError(
                f"endpoint {cfg.endpoint!r} is not a loopback / private address. The agent is for the simulator only; "
                "set allow_non_local: true only if you really mean it")
        from pymavlink import mavutil                      # imported here so tests and --selftest do not need a connection
        self._mavutil = mavutil
        self.cfg = cfg
        self.master = mavutil.mavlink_connection(cfg.endpoint, source_system=cfg.source_system,
                                                 source_component=cfg.source_component, autoreconnect=True)

    def recv(self, timeout: float = 0.2):
        return self.master.recv_match(blocking=True, timeout=timeout)

    def set_mode(self, name: str) -> None:
        name = name.upper()
        if name not in PERMITTED_MODES:
            raise LinkError(f"mode {name} is not in the permitted list {PERMITTED_MODES}")
        if not self.master.target_system:
            raise LinkError("no aircraft heartbeat seen yet, target system unknown")
        mapping = self.master.mode_mapping() or {}
        inverse = {v: k for k, v in mapping.items()}
        if name not in inverse:
            raise LinkError(f"this vehicle has no mode called {name}")
        mav = self._mavutil.mavlink
        self.master.mav.command_long_send(self.master.target_system, self.master.target_component or 1,
                                          mav.MAV_CMD_DO_SET_MODE, 0, mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                                          inverse[name], 0, 0, 0, 0, 0)

    def close(self) -> None:
        try:
            self.master.close()
        except Exception:
            pass
