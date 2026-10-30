from __future__ import annotations

from typing import Any


class SourceError(RuntimeError):
    pass


class MavlinkSource:
    def __init__(self, connection: str, message_types: tuple[str, ...] | None = None) -> None:
        try:
            from pymavlink import mavutil
        except ImportError as exc:
            raise SourceError(
                "pymavlink is not installed; run: python -m pip install -r requirements.txt"
            ) from exc
        try:
            self._mav = mavutil.mavlink_connection(connection, dialect="ardupilotmega")
        except Exception as exc:
            raise SourceError(f"could not open MAVLink connection {connection!r}: {exc}") from exc
        self.connection = connection
        self.message_types = message_types or (
            "HEARTBEAT",
            "GPS_RAW_INT",
            "GLOBAL_POSITION_INT",
            "VFR_HUD",
        )

    def recv(self, timeout: float = 0.5) -> Any | None:
        return self._mav.recv_match(blocking=True, timeout=timeout, type=list(self.message_types))

    def close(self) -> None:
        try:
            self._mav.close()
        except Exception:
            pass
