"""Receive-only listener for the ground liveness beacon (a GCS HEARTBEAT from the backend).

It never sends. The agent judges the ground link only from this beacon when link.beacon_endpoint is set.
"""
from __future__ import annotations

from typing import Any, Optional

from .telemetry import MAV_TYPE_GCS


class BeaconListener:
    def __init__(self, endpoint: str = "", sysid: int = 254, connection: Any = None) -> None:
        self.sysid = sysid
        self.last_t: Optional[float] = None
        self.conn = connection
        if self.conn is None:
            from pymavlink import mavutil                      # noqa: PLC0415
            self.conn = mavutil.mavlink_connection(endpoint)

    def feed(self, msg, now: float) -> None:
        try:
            if msg.get_type() == "HEARTBEAT" and int(msg.type) == MAV_TYPE_GCS and int(msg.get_srcSystem()) == self.sysid:
                self.last_t = now
        except Exception:
            pass

    def poll(self, now: float) -> Optional[float]:
        """Read everything waiting, without blocking. Returns the time of the last valid beacon, or None."""
        for _ in range(100):
            try:
                msg = self.conn.recv_match(blocking=False)
            except Exception:
                break
            if msg is None:
                break
            self.feed(msg, now)
        return self.last_t

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
