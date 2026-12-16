"""MAVLink connection. The ONLY file in this package that sends anything to the aircraft.

It can send exactly one thing: a flight-mode change, to a mode name that is in the code-level permitted list.
"""
from __future__ import annotations

from typing import Optional

from .config import PERMITTED_MODES, AgentConfig, ConfigError, endpoint_is_local
from .telemetry import NON_AIRCRAFT_TYPES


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
        # The target is taken from the AIRCRAFT's heartbeat. pymavlink would take the first heartbeat it sees,
        # and MAVProxy's own GCS heartbeat (sysid 255) arrives on this port too (seen live on SITL, 16 Dec).
        self.target: Optional[tuple] = None              # (sysid, compid, mav_type)

    def recv(self, timeout: float = 0.2):
        msg = self.master.recv_match(blocking=True, timeout=timeout)
        if msg is not None:
            self.observe(msg)
        return msg

    def observe(self, msg) -> None:
        """Remember the first aircraft that sends a heartbeat (GCS, gimbal, camera... are ignored)."""
        if msg.get_type() != "HEARTBEAT" or self.target is not None:
            return
        mav_type = int(getattr(msg, "type", -1))
        if mav_type in NON_AIRCRAFT_TYPES:
            return
        self.target = (int(msg.get_srcSystem()), int(msg.get_srcComponent()), mav_type)

    def set_mode(self, name: str) -> None:
        name = name.upper()
        if name not in PERMITTED_MODES:
            raise LinkError(f"mode {name} is not in the permitted list {PERMITTED_MODES}")
        if self.target is None:
            raise LinkError("no aircraft heartbeat seen yet, target system unknown")
        sysid, compid, mav_type = self.target
        mapping = self._mavutil.mode_mapping_byname(mav_type) or {}
        if name not in mapping:
            raise LinkError(f"this vehicle (MAV_TYPE {mav_type}) has no mode called {name}")
        mav = self._mavutil.mavlink
        self.master.mav.command_long_send(sysid, compid or 1,
                                          mav.MAV_CMD_DO_SET_MODE, 0, mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                                          mapping[name], 0, 0, 0, 0, 0)

    def close(self) -> None:
        try:
            self.master.close()
        except Exception:
            pass
