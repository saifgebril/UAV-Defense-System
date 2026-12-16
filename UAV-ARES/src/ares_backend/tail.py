from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class JsonlTailer:
    """Follows the newest ``<pattern>`` file in a folder and returns its new JSON lines.

    * Only complete lines are parsed; a half-written last line waits for the next poll.
    * When a newer file appears (a new monitor run) the tailer switches to it and
      reports ``new_file=True``.
    * A file that shrinks (truncated/replaced) is read again from the start.
    * Unparsable lines are counted in ``bad_lines`` and skipped.
    """

    def __init__(self, directory: Path, pattern: str) -> None:
        self.directory = Path(directory)
        self.pattern = pattern
        self.current: Path | None = None
        self._offset = 0
        self._partial = b""
        self.bad_lines = 0
        self.lines_read = 0

    def _newest(self) -> Path | None:
        try:
            files = [p for p in self.directory.glob(self.pattern) if p.is_file()]
        except OSError:
            return None
        if not files:
            return None
        return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name))

    def poll(self) -> tuple[list[dict[str, Any]], bool]:
        newest = self._newest()
        new_file = False
        if newest is None:
            return [], False
        if newest != self.current:
            self.current = newest
            self._offset = 0
            self._partial = b""
            new_file = True
        try:
            size = self.current.stat().st_size
            if size < self._offset:  # truncated or replaced
                self._offset = 0
                self._partial = b""
            if size == self._offset:
                return [], new_file
            with open(self.current, "rb") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
        except OSError:
            return [], new_file
        self._offset += len(chunk)
        data = self._partial + chunk
        *complete, self._partial = data.split(b"\n")
        records: list[dict[str, Any]] = []
        for raw in complete:
            raw = raw.strip()
            if not raw:
                continue
            try:
                value = json.loads(raw)
            except ValueError:                      # JSONDecodeError and UnicodeDecodeError
                self.bad_lines += 1
                continue
            if isinstance(value, dict):
                records.append(value)
                self.lines_read += 1
            else:
                self.bad_lines += 1
        return records, new_file
