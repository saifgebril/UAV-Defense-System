from __future__ import annotations

import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from course_monitor import CourseMonitor, load_config
from course_monitor.cli import configure_logging


def main() -> int:
    configure_logging("INFO")
    config = load_config(Path(__file__).with_name("monitor.yaml"))
    monitor = CourseMonitor(config)
    monitor.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
