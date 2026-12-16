"""Ground liveness beacon: a MAVLink HEARTBEAT (type GCS) sent to the onboard agent, and nothing else.

The agent judges the ground link from it. It is not a command and it does not go to the autopilot: the target
is the agent's own listening port (agent.yaml link.beacon_endpoint). Nothing but heartbeat_send is ever called.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from .config import BeaconConfig

LOGGER = logging.getLogger("ares_backend")
MAV_COMP_ID_MISSIONPLANNER = 190


def _default_connect(cfg: BeaconConfig):
    from pymavlink import mavutil  # noqa: PLC0415

    return mavutil.mavlink_connection(cfg.target, source_system=cfg.sysid, source_component=MAV_COMP_ID_MISSIONPLANNER)


class GroundBeacon:
    def __init__(self, cfg: BeaconConfig, connect: Callable[[BeaconConfig], Any] | None = None) -> None:
        self.cfg = cfg
        self._connect = connect or _default_connect
        self._conn: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.sent = 0
        self.last_error: str | None = None

    def send_once(self) -> None:
        """Send one heartbeat. Raises on error; the loop catches it."""
        if self._conn is None:
            self._conn = self._connect(self.cfg)
        from pymavlink.dialects.v20 import common as mav  # noqa: PLC0415

        self._conn.mav.heartbeat_send(mav.MAV_TYPE_GCS, mav.MAV_AUTOPILOT_INVALID, 0, 0, mav.MAV_STATE_ACTIVE)
        self.sent += 1

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.send_once()
                self.last_error = None
            except Exception as exc:  # a failed send must never crash the backend; it shows in /api/status
                self.last_error = f"{type(exc).__name__}: {exc}"
                self._close()
            self._stop.wait(self.cfg.interval_s)
        self._close()

    def _close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def start(self) -> None:
        if not self.cfg.enabled or (self._thread is not None and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ares-beacon", daemon=True)
        self._thread.start()
        LOGGER.info("Ground beacon: liveness heartbeat to %s every %ss", self.cfg.target, self.cfg.interval_s)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def status(self) -> dict[str, Any]:
        return {"enabled": self.cfg.enabled, "target": self.cfg.target if self.cfg.enabled else None,
                "sent": self.sent, "last_error": self.last_error}
