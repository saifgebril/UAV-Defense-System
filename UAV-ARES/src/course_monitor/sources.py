from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

# Messages the monitor and the telemetry feed need.
DEFAULT_MESSAGE_TYPES: tuple[str, ...] = (
    "HEARTBEAT",
    "GPS_RAW_INT",
    "GLOBAL_POSITION_INT",
    "VFR_HUD",
    "ATTITUDE",
    "SCALED_PRESSURE",
    "MISSION_CURRENT",
    "NAV_CONTROLLER_OUTPUT",
)


class SourceError(RuntimeError):
    pass


class MavlinkSource:
    """Live MAVLink connection (UDP/TCP/serial). Read-only."""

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
        self.message_types = message_types or DEFAULT_MESSAGE_TYPES

    def recv(self, timeout: float = 0.5) -> Any | None:
        return self._mav.recv_match(blocking=True, timeout=timeout, type=list(self.message_types))

    def close(self) -> None:
        try:
            self._mav.close()
        except Exception:
            pass


class ReplaySource:
    """Replays a saved MAVLink ``.tlog`` through the same code path as live telemetry.

    The monitor normally times itself with ``time.monotonic()``. For a replay that
    would break the stale-GPS and link-loss logic, so the source owns a *virtual
    clock* driven by the recorded message timestamps. Pass ``source.clock`` and
    ``source.wall_clock`` to ``CourseMonitor`` (the CLI does this).

    ``speed``:
      * ``1.0`` real time, ``5.0`` five times faster, and so on (the source sleeps);
      * ``None`` or ``0`` as fast as possible (no sleeping; virtual time still advances).

    Like a live link, ``recv`` returns ``None`` when the recording has a gap longer
    than ``timeout`` (virtual seconds advance in ``timeout`` steps), so a recorded
    outage is seen by the monitor as an outage. When the file is finished
    ``exhausted`` becomes true and ``recv`` keeps returning ``None``.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        speed: float | None = 1.0,
        message_types: tuple[str, ...] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        real_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        try:
            from pymavlink import mavutil
        except ImportError as exc:
            raise SourceError(
                "pymavlink is not installed; run: python -m pip install -r requirements.txt"
            ) from exc
        file_path = Path(path).expanduser()
        if not file_path.is_file():
            raise SourceError(f"replay file not found: {file_path}")
        if speed is not None and (speed < 0 or speed != speed):
            raise SourceError("replay speed must be a positive number, or 0/None for maximum speed")
        try:
            # mavlogfile reads timestamped .tlog files whatever their suffix.
            self._log = mavutil.mavlogfile(str(file_path))
        except Exception as exc:
            raise SourceError(f"could not open replay file {str(file_path)!r}: {exc}") from exc
        self.path = file_path
        self.message_types = message_types or DEFAULT_MESSAGE_TYPES
        self.speed = speed if speed else None
        self._sleep = sleep
        self._real_clock = real_clock

        self._pending: Any | None = None
        self._first_ts: float | None = None
        self._virtual_s = 0.0  # seconds since the first recorded message
        self._real_start: float | None = None
        self.exhausted = False
        self.messages_read = 0

    # -- virtual time ---------------------------------------------------------
    def clock(self) -> float:
        """Monotonic-style seconds since the first message (virtual time)."""
        return self._virtual_s

    def wall_clock(self) -> datetime:
        base = self._first_ts if self._first_ts is not None else 0.0
        return datetime.fromtimestamp(base + self._virtual_s, tz=timezone.utc)

    @property
    def first_timestamp(self) -> float | None:
        return self._first_ts

    # -- reading ---------------------------------------------------------------
    def _next_message(self) -> Any | None:
        if self._pending is not None:
            message, self._pending = self._pending, None
            return message
        try:
            return self._log.recv_match(blocking=False, type=list(self.message_types))
        except Exception as exc:  # a damaged log is reported, not silently ignored
            raise SourceError(f"error while reading {self.path}: {exc}") from exc

    def _pace(self, target_virtual_s: float) -> None:
        if self.speed is None:
            return
        if self._real_start is None:
            self._real_start = self._real_clock()
        due = self._real_start + target_virtual_s / self.speed
        delay = due - self._real_clock()
        if delay > 0:
            self._sleep(delay)

    def recv(self, timeout: float = 0.5) -> Any | None:
        if self.exhausted:
            return None
        message = self._next_message()
        if message is None:
            self.exhausted = True
            return None
        stamp = getattr(message, "_timestamp", None)
        if stamp is None or stamp != stamp:
            self.messages_read += 1
            return message
        if self._first_ts is None:
            self._first_ts = float(stamp)
        target = float(stamp) - self._first_ts
        if target < self._virtual_s:  # out-of-order record: never go back in time
            target = self._virtual_s
        if timeout > 0 and target - self._virtual_s > timeout:
            # A silent gap: advance in `timeout` steps, as a live receive would.
            self._pending = message
            self._virtual_s += timeout
            self._pace(self._virtual_s)
            return None
        self._virtual_s = target
        self._pace(self._virtual_s)
        self.messages_read += 1
        return message

    def close(self) -> None:
        try:
            self._log.close()
        except Exception:
            pass
