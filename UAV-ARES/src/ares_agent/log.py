"""Decision log (JSON lines) and a small status file. The dashboard / backend can read both."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class EventLog:
    def __init__(self, log_dir: Optional[Path], keep: int = 2000) -> None:
        self.dir = Path(log_dir) if log_dir else None
        self.events: List[Dict[str, Any]] = []
        self.keep = keep
        self.write_errors = 0
        self._fh = None
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.dir / "agent_decisions.jsonl", "a", encoding="utf-8")

    def emit(self, event: str, t: float, /, **fields: Any) -> Dict[str, Any]:
        ev = {"schema": "ares.agent/1", "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "t": round(float(t), 3),
              "event": event, **fields}
        self.events.append(ev)
        if len(self.events) > self.keep:
            del self.events[: len(self.events) - self.keep]
        if self._fh:
            try:
                self._fh.write(json.dumps(ev, default=str) + "\n")
                self._fh.flush()
            except (OSError, ValueError):
                self.write_errors += 1
        return ev

    def kinds(self) -> List[str]:
        return [e["event"] for e in self.events]

    def find(self, kind: str) -> List[Dict[str, Any]]:
        return [e for e in self.events if e["event"] == kind]

    def write_status(self, status: Dict[str, Any]) -> None:
        if not self.dir:
            return
        try:
            tmp = self.dir / "agent_status.json.tmp"
            tmp.write_text(json.dumps(status, indent=2, default=str), encoding="utf-8")
            tmp.replace(self.dir / "agent_status.json")
        except (OSError, ValueError):
            self.write_errors += 1

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
