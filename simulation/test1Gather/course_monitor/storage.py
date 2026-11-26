from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from .models import MonitorStatus, MonitorView


CSV_HEADERS = [
    "timestamp_utc",
    "monotonic_time",
    "status",
    "status_detail",
    "lat",
    "lon",
    "relative_altitude_m",
    "ground_speed_mps",
    "course_over_ground_deg",
    "fix_type",
    "fix_label",
    "satellites",
    "cross_track_m",
    "threshold_m",
    "alert_active",
    "alert_text",
    "mode",
    "armed",
    # Appended columns (never rename or reorder the ones above: the dashboard reads them).
    "time_boot_ms",
    "vehicle_type",
    "altitude_msl_m",
    "eph_m",
    "epv_m",
    "position_source",
    "speed_source",
    "cog_source",
]


class TelemetryLogger:
    """Persistent telemetry logger writing CSV and JSONL files to disk."""

    def __init__(self, results_dir: Path, clock: callable) -> None:
        self._results_dir = results_dir
        self._clock = clock
        self._record_count = 0
        self._last_flush_mono = self._clock()

        self._results_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._csv_path = self._results_dir / f"telemetry_{timestamp}.csv"
        self._jsonl_path = self._results_dir / f"telemetry_{timestamp}.jsonl"

        self._csv_file = open(self._csv_path, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._csv_file)
        self._writer.writerow(CSV_HEADERS)
        self._csv_file.flush()

        self._jsonl_file = open(self._jsonl_path, "w", encoding="utf-8")
        self._record_count = 0
        self._last_flush_mono = self._clock()

    def _flush_if_needed(self) -> None:
        now = self._clock()
        if self._record_count >= 50 or now - self._last_flush_mono >= 1.0:
            self._flush()

    def _flush(self) -> None:
        self._csv_file.flush()
        self._jsonl_file.flush()
        self._csv_file.flush()
        self._jsonl_file.flush()
        self._record_count = 0
        self._last_flush_mono = self._clock()

    def log(self, view: MonitorView) -> None:
        """Write one telemetry record from a MonitorView."""
        mono = self._clock()

        # Format timestamp_utc as ISO string matching existing convention
        ts_utc = view.timestamp_utc
        if ts_utc is not None:
            ts_str = ts_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            ts_str = ""

        # Format monotonic time
        mono_str = f"{mono:.6f}"

        # Build the record values - using .value for MonitorStatus enum
        status_val = (
            view.status.value if isinstance(view.status, MonitorStatus) else str(view.status)
        )

        record = {
            "timestamp_utc": ts_str,
            "monotonic_time": mono_str,
            "status": status_val,
            "status_detail": view.status_detail,
            "lat": view.lat,
            "lon": view.lon,
            "relative_altitude_m": view.relative_altitude_m,
            "ground_speed_mps": view.ground_speed_mps,
            "course_over_ground_deg": view.course_over_ground_deg,
            "fix_type": view.fix_type,
            "fix_label": view.fix_label,
            "satellites": view.satellites,
            "cross_track_m": view.cross_track_m,
            "threshold_m": view.threshold_m,
            "alert_active": view.alert_active,
            "alert_text": view.alert_text,
            "mode": view.mode,
            "armed": view.armed,
            "time_boot_ms": view.time_boot_ms,
            "vehicle_type": view.vehicle_type,
            "altitude_msl_m": view.altitude_msl_m,
            "eph_m": view.eph_m,
            "epv_m": view.epv_m,
            "position_source": "GLOBAL_POSITION_INT",
            "speed_source": "GLOBAL_POSITION_INT",
            "cog_source": view.cog_source,
        }

        # Write CSV row
        self._writer.writerow([record.get(h, "") for h in CSV_HEADERS])
        self._csv_file.flush()

        # Write JSONL line
        self._jsonl_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._jsonl_file.flush()

        self._record_count += 1
        self._flush_if_needed()

    def close(self) -> None:
        """Flush and close both files safely."""
        try:
            self._flush()
        finally:
            try:
                self._csv_file.close()
            except Exception:
                pass
            try:
                self._jsonl_file.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()