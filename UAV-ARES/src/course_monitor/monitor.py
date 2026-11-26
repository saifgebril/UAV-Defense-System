from __future__ import annotations

import logging
import math
import time
import webbrowser
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .alerts import AlertEmitter, Condition
from .config import AppConfig
from .feed import TelemetryFeed
from .geo import haversine_m, initial_bearing_deg, is_usable_position, project_point_to_route
from .models import (
    MIN_FIX_TYPE_LABELS,
    MonitorStatus,
    MonitorView,
    RouteProjection,
    TrackPoint,
    fix_label,
)
from .render_map import MapRenderer
from .telemetry import parse_update
from .storage import TelemetryLogger


LOGGER = logging.getLogger("course_monitor")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime | None) -> str:
    if value is None:
        return "--"
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "--"
    return f"{value:.{digits}f}"


class CourseMonitor:
    def __init__(
        self,
        config: AppConfig,
        *,
        logger: logging.Logger | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.config = config
        self.course = config.course
        self._log = logger or LOGGER
        self._clock = clock
        self._wall_clock = wall_clock
        self._renderer = MapRenderer(config, config.course)

        self._track: deque[TrackPoint] = deque(maxlen=config.track.max_points)
        self._track_segment = 0
        self._position: TrackPoint | None = None
        self._position_mono: float | None = None
        self._last_known: TrackPoint | None = None
        self._invalid_coords_mono: float | None = None

        self._fix_type: int | None = None
        self._fix_mono: float | None = None
        self._satellites: int | None = None
        self._eph_m: float | None = None
        self._epv_m: float | None = None

        self._relative_altitude_m: float | None = None
        self._speed_mps: float | None = None
        self._speed_mono: float | None = None
        self._cog_deg: float | None = None
        self._cog_mono: float | None = None
        self._cog_source: str | None = None

        self._mode: str | None = None
        self._armed: bool | None = None

        self._status = MonitorStatus.NO_DATA
        self._status_detail = "no GPS position received yet"
        self._cross_track_m: float | None = None
        self._projection: RouteProjection | None = None

        self._alert_active = False
        self._alert_text: str | None = None
        self._last_deviation_alert_mono: float | None = None

        self._last_status_signature: tuple[str, bool] | None = None
        self._last_status_log_mono: float | None = None
        self._last_render_mono: float | None = None
        self._rendered_once = False
        self._render_error_logged = False

        log_dir = self.config.telemetry.log_dir or (self.config.config_path.parent / "results" / "logs")
        self._storage = TelemetryLogger(log_dir, clock)

        # Machine-readable outputs for the detector / API / dashboard.
        self._feed: TelemetryFeed | None = None
        self._alerts: AlertEmitter | None = None
        if self.config.feed.enabled:
            self._feed = TelemetryFeed(
                log_dir,
                wall_clock=wall_clock,
                system_id=self.config.telemetry.system_id,
            )
            self._alerts = AlertEmitter(
                log_dir,
                repeat_s=self.config.thresholds.alert_repeat_s,
                history=self.config.feed.alert_history,
            )

        self._t0_mono: float | None = None
        self._last_msg_mono: float | None = None
        self._vehicle_type: str | None = None
        self._time_boot_ms: int | None = None
        self._altitude_msl_m: float | None = None
        self._position_age_s: float | None = None
        self._near_waypoint_m: float | None = None
        self._effective_threshold_m = self.config.thresholds.cross_track_m
        self._new_position = False
        self._last_row_signature: tuple[str, bool] | None = None
        self._last_row_mono: float | None = None

    def _accepts_system(self, msg: Any) -> bool:
        configured = self.config.telemetry.system_id
        if configured is None:
            return True
        getter = getattr(msg, "get_srcSystem", None)
        if getter is None:
            return True
        try:
            return int(getter()) == int(configured)
        except Exception:
            return True

    def ingest(self, msg: Any) -> None:
        if not self._accepts_system(msg):
            return
        now = self._clock()
        wall = self._wall_clock()
        self._last_msg_mono = now
        if self._t0_mono is None:
            self._t0_mono = now
        record_ready = self._feed.update(msg) if self._feed is not None else False
        update = parse_update(msg)
        if update is None:
            return

        # GLOBAL_POSITION_INT is the sole authority for map position and speed.
        # GPS_RAW_INT still supplies GPS quality; VFR_HUD must not override speed.
        is_fused_position = update.msg_type == "GLOBAL_POSITION_INT"

        if update.fix_type is not None:
            self._fix_type = update.fix_type
            self._fix_mono = now
        if update.satellites is not None:
            self._satellites = update.satellites
        if update.eph_m is not None:
            self._eph_m = update.eph_m
        if update.epv_m is not None:
            self._epv_m = update.epv_m
        if update.relative_altitude_m is not None:
            self._relative_altitude_m = update.relative_altitude_m
        if is_fused_position and update.ground_speed_mps is not None:
            self._speed_mps = update.ground_speed_mps
            self._speed_mono = now
        if update.course_over_ground_deg is not None:
            self._cog_deg = update.course_over_ground_deg % 360.0
            self._cog_mono = now
            self._cog_source = "gps"
        if update.mode is not None:
            self._mode = update.mode
        if update.armed is not None:
            self._armed = update.armed
        if update.vehicle_type is not None:
            self._vehicle_type = update.vehicle_type
        if is_fused_position:
            self._new_position = True
            if update.time_boot_ms is not None:
                self._time_boot_ms = update.time_boot_ms
            if update.altitude_m is not None:
                self._altitude_msl_m = update.altitude_m

        if is_fused_position and (update.lat is not None or update.lon is not None):
            if is_usable_position(update.lat, update.lon):
                assert update.lat is not None and update.lon is not None
                self._position = TrackPoint(lat=update.lat, lon=update.lon, timestamp_utc=wall)
                self._position_mono = now
                self._invalid_coords_mono = None
            else:
                self._invalid_coords_mono = now

        self._evaluate(now, wall)

        if record_ready and self._feed is not None:
            record = self._feed.build_record(self._course_fields())
            if record is not None:
                self._feed.write(record)

    def _course_fields(self) -> dict[str, Any]:
        """Course-monitor results appended to every telemetry feed record."""
        return {
            "course_status": self._status.value,
            "cross_track_m": None if self._cross_track_m is None else round(self._cross_track_m, 2),
            "course_limit_m": round(self._effective_threshold_m, 2),
            "course_alert_active": self._alert_active,
        }

    def _fix_is_usable(self, now: float) -> tuple[bool, str]:
        stale_after = self.config.telemetry.stale_after_s
        minimum = self.config.telemetry.min_fix_type
        minimum_text = MIN_FIX_TYPE_LABELS.get(minimum, f"type {minimum} or better")
        if self._fix_type is None:
            return False, "GPS fix quality unknown (no GPS_RAW_INT received)"
        if self._fix_mono is None or now - self._fix_mono > stale_after:
            return False, "GPS fix quality data is stale"
        if self._fix_type < minimum:
            return False, f"GPS fix {fix_label(self._fix_type)} is below required {minimum_text}"
        return True, "GPS fix valid"

    def _evaluate(self, now: float, wall: datetime) -> None:
        previous_status = self._status
        stale_after = self.config.telemetry.stale_after_s
        position_age = now - self._position_mono if self._position_mono is not None else None
        self._position_age_s = position_age
        self._effective_threshold_m = self.config.thresholds.cross_track_m
        self._near_waypoint_m = None
        invalid_recent = (
            self._invalid_coords_mono is not None
            and now - self._invalid_coords_mono <= stale_after
        )

        if self._position is None and not invalid_recent:
            status = MonitorStatus.NO_DATA
            detail = "no GPS position received yet"
        elif self._position is None:
            status = MonitorStatus.INVALID_FIX
            detail = "invalid or unusable GPS coordinates received"
        elif position_age is not None and position_age > stale_after:
            status = MonitorStatus.STALE
            detail = f"GPS position is stale ({position_age:.1f} s old; limit {stale_after:.1f} s)"
        elif invalid_recent:
            status = MonitorStatus.INVALID_FIX
            detail = "invalid or unusable GPS coordinates received"
        else:
            fix_ok, fix_detail = self._fix_is_usable(now)
            if not fix_ok:
                status = MonitorStatus.INVALID_FIX
                detail = fix_detail
            else:
                status = MonitorStatus.OK
                detail = "GPS fix valid and position is current"

        cross_track: float | None = None
        projection: RouteProjection | None = None
        if status == MonitorStatus.OK and self._position is not None:
            assert self._position is not None
            starts_new_segment = previous_status != MonitorStatus.OK and bool(self._track)
            if starts_new_segment:
                self._track_segment += 1
            previous_track_point = None if starts_new_segment else (self._track[-1] if self._track else None)
            if previous_track_point is not None:
                movement = haversine_m(
                    previous_track_point.lat,
                    previous_track_point.lon,
                    self._position.lat,
                    self._position.lon,
                )
                if self._cog_source != "gps" or self._cog_deg is None or (
                    self._cog_mono is not None and now - self._cog_mono > stale_after
                ):
                    if movement >= max(self.config.track.min_spacing_m, 0.5):
                        self._cog_deg = initial_bearing_deg(
                            previous_track_point.lat,
                            previous_track_point.lon,
                            self._position.lat,
                            self._position.lon,
                        )
                        self._cog_mono = now
                        self._cog_source = "derived"
            projection = project_point_to_route(self.course, self._position.lat, self._position.lon)
            cross_track = projection.distance_m
            limits = self.config.thresholds
            if limits.corner_radius_m > 0.0 and limits.corner_allowance_m > 0.0:
                self._near_waypoint_m = min(
                    haversine_m(w.lat, w.lon, self._position.lat, self._position.lon)
                    for w in self.course.waypoints
                )
                if self._near_waypoint_m <= limits.corner_radius_m:
                    self._effective_threshold_m = limits.cross_track_m + limits.corner_allowance_m
            self._last_known = TrackPoint(
                lat=self._position.lat,
                lon=self._position.lon,
                timestamp_utc=self._position.timestamp_utc,
                segment=self._track_segment,
            )
            required_spacing = max(self.config.track.min_spacing_m, 0.01)
            should_append = starts_new_segment or not self._track
            if not should_append and previous_track_point is not None:
                should_append = (
                    haversine_m(
                        previous_track_point.lat,
                        previous_track_point.lon,
                        self._position.lat,
                        self._position.lon,
                    )
                    >= required_spacing
                )
            if should_append:
                self._track.append(
                    TrackPoint(
                        lat=self._position.lat,
                        lon=self._position.lon,
                        timestamp_utc=self._position.timestamp_utc,
                        segment=self._track_segment,
                    )
                )

        self._status = status
        self._status_detail = detail
        self._cross_track_m = cross_track
        self._projection = projection

        self._update_deviation_alert(now, status, cross_track)
        self._log_status_transition(now, previous_status, status, position_age)
        self._emit_alerts(now, wall)

    def _update_deviation_alert(self, now: float, status: MonitorStatus, cross_track: float | None) -> None:
        threshold = self._effective_threshold_m
        hysteresis = self.config.thresholds.hysteresis_m
        if status == MonitorStatus.OK and cross_track is not None and cross_track > threshold:
            self._alert_text = (
                f"cross-track error {cross_track:.1f} m exceeds threshold {threshold:.1f} m"
            )
            if not self._alert_active:
                self._alert_active = True
                self._last_deviation_alert_mono = now
                self._log.warning("ALERT: %s", self._alert_text)
            elif (
                self._last_deviation_alert_mono is None
                or now - self._last_deviation_alert_mono >= self.config.thresholds.alert_repeat_s
            ):
                self._last_deviation_alert_mono = now
                self._log.warning("ALERT (still active): %s", self._alert_text)
            return

        if self._alert_active:
            if status != MonitorStatus.OK or cross_track is None:
                self._alert_active = False
                self._alert_text = None
                self._log.info("Cross-track alert cleared: telemetry is not current")
                return
            if cross_track < threshold - hysteresis:
                self._alert_active = False
                self._alert_text = None
                self._log.info(
                    "Cross-track alert cleared: %.1f m is below %.1f m",
                    cross_track,
                    threshold - hysteresis,
                )

    def _emit_alerts(self, now: float, wall: datetime) -> None:
        if self._alerts is None:
            return
        thresholds = self.config.thresholds
        stale_after = self.config.telemetry.stale_after_s
        conditions: dict[str, Condition | None] = {}

        # On the ground, before arming, a GPS without a lock is normal: no course/GPS alerts.
        armed_ok = (not thresholds.alert_only_when_armed) or self._armed is True

        cross_track = self._cross_track_m
        if armed_ok and self._alert_active and cross_track is not None:
            limit = self._effective_threshold_m
            conditions["M1_COURSE_DEVIATION"] = Condition(
                severity="CRITICAL" if cross_track > 2.0 * limit else "WARNING",
                description=f"Aircraft is {cross_track:.1f} m off the planned course (limit {limit:.1f} m).",
                observed=cross_track,
                threshold=limit,
                unit="meters",
                hint="Aircraft left the planned route. Check navigation integrity and the flight mode.",
            )

        if armed_ok and self._status == MonitorStatus.STALE and thresholds.alert_on_stale:
            age = self._position_age_s or 0.0
            conditions["M2_GPS_STALE"] = Condition(
                severity="CRITICAL",
                description=f"GPS position is stale ({age:.1f} s old; limit {stale_after:.1f} s). Position data is not current.",
                observed=age,
                threshold=stale_after,
                unit="seconds",
                hint="Position updates stopped. Possible GPS loss, jamming or telemetry interruption.",
                confidence=0.95,
            )

        # Not an alert while the very first GPS_RAW_INT has simply not arrived yet.
        fix_known = self._fix_type is not None or self._invalid_coords_mono is not None
        if armed_ok and self._status == MonitorStatus.INVALID_FIX and thresholds.alert_on_invalid_fix and fix_known:
            fix = self._fix_type if self._fix_type is not None else -1
            conditions["M3_GPS_INVALID_FIX"] = Condition(
                severity="CRITICAL" if 0 <= fix < 2 else "WARNING",
                description=(
                    f"GPS fix is invalid or below the required quality: {self._status_detail} "
                    f"(fix {fix_label(self._fix_type)}, satellites {self._satellites if self._satellites is not None else '--'})."
                ),
                observed=float(fix),
                threshold=float(self.config.telemetry.min_fix_type),
                unit="fix_type",
                hint="Position may be unreliable. Possible GPS jamming or poor reception.",
            )

        if self._last_msg_mono is not None:
            silent = now - self._last_msg_mono
            if silent > thresholds.link_loss_after_s:
                conditions["M4_LINK_LOSS"] = Condition(
                    severity="CRITICAL",
                    description=(
                        f"Heartbeat lost: no MAVLink telemetry for {silent:.1f} s "
                        f"(link timeout {thresholds.link_loss_after_s:.1f} s)."
                    ),
                    observed=silent,
                    threshold=thresholds.link_loss_after_s,
                    unit="seconds",
                    hint="Telemetry link is down. The aircraft state is unknown until it recovers.",
                    confidence=0.95,
                )

        known = self._last_known or self._position
        context = {
            "flight_mode": self._mode,
            "is_armed": self._armed,
            "lat": None if known is None else round(known.lat, 7),
            "lon": None if known is None else round(known.lon, 7),
            "alt_rel_m": None if self._relative_altitude_m is None else round(self._relative_altitude_m, 2),
            "groundspeed_mps": None if self._speed_mps is None else round(self._speed_mps, 2),
        }
        t0 = self._t0_mono if self._t0_mono is not None else now
        events = self._alerts.observe(now, now - t0, wall.timestamp(), conditions, context)
        for event in events:
            self._log.info(
                "ALERT EVENT %s %s %s: %s",
                event["alert_id"], event["state"], event["rule_id"], event["description"],
            )

    def _log_status_transition(
        self,
        now: float,
        previous: MonitorStatus,
        current: MonitorStatus,
        position_age: float | None,
    ) -> None:
        if current == previous:
            return
        if current == MonitorStatus.STALE and self.config.thresholds.alert_on_stale:
            age_text = f"{position_age:.1f} s" if position_age is not None else "unknown age"
            self._log.warning(
                "ALERT: UAV telemetry is stale (%s); position is NOT current",
                age_text,
            )
        elif current == MonitorStatus.INVALID_FIX and self.config.thresholds.alert_on_invalid_fix:
            self._log.warning("ALERT: GPS fix is not usable: %s", self._status_detail)
        elif current == MonitorStatus.OK and previous in {MonitorStatus.STALE, MonitorStatus.INVALID_FIX}:
            self._log.info("Telemetry recovered: GPS position is current again")

    def _current_speed(self, now: float) -> float | None:
        if self._speed_mps is None or self._speed_mono is None:
            return None
        if now - self._speed_mono > self.config.telemetry.stale_after_s:
            return None
        return self._speed_mps

    def _current_cog(self, now: float) -> float | None:
        if self._cog_deg is None or self._cog_mono is None:
            return None
        if now - self._cog_mono > self.config.telemetry.stale_after_s:
            return None
        return self._cog_deg

    def _view(self, now: float, wall: datetime) -> MonitorView:
        current = self._status == MonitorStatus.OK
        age = now - self._position_mono if self._position_mono is not None else None
        return MonitorView(
            status=self._status,
            status_detail=self._status_detail,
            lat=self._position.lat if current and self._position is not None else None,
            lon=self._position.lon if current and self._position is not None else None,
            relative_altitude_m=self._relative_altitude_m if current else None,
            ground_speed_mps=self._current_speed(now) if current else None,
            course_over_ground_deg=self._current_cog(now) if current else None,
            fix_type=self._fix_type,
            fix_label=fix_label(self._fix_type),
            satellites=self._satellites,
            eph_m=self._eph_m,
            epv_m=self._epv_m,
            last_update_utc=self._position.timestamp_utc if self._position is not None else None,
            age_s=age,
            cross_track_m=self._cross_track_m if current else None,
            threshold_m=self._effective_threshold_m,
            hysteresis_m=self.config.thresholds.hysteresis_m,
            projection=self._projection if current else None,
            alert_active=self._alert_active,
            alert_text=self._alert_text,
            track=tuple(self._track),
            last_known=self._last_known,
            mode=self._mode,
            armed=self._armed,
            timestamp_utc=wall,
            time_boot_ms=self._time_boot_ms,
            vehicle_type=self._vehicle_type,
            altitude_msl_m=self._altitude_msl_m if current else None,
            cog_source=self._cog_source if current else None,
        )

    def snapshot(self) -> MonitorView:
        now = self._clock()
        wall = self._wall_clock()
        self._evaluate(now, wall)
        return self._view(now, wall)

    def _status_line(self, view: MonitorView) -> str:
        parts = [f"[{_iso_utc(view.timestamp_utc)}] {view.status.value}"]
        if view.status == MonitorStatus.OK:
            parts.append(f"pos {_fmt(view.lat, 6)},{_fmt(view.lon, 6)}")
            parts.append(f"fix {view.fix_label}")
            if view.satellites is not None:
                parts.append(f"satellites {view.satellites}")
            parts.append(f"ground speed {_fmt(view.ground_speed_mps)} m/s")
            parts.append(f"COG {_fmt(view.course_over_ground_deg)} deg")
            parts.append(f"cross-track {_fmt(view.cross_track_m)} m / limit {_fmt(view.threshold_m)} m")
            parts.append(f"age {_fmt(view.age_s)} s")
            if view.alert_active:
                parts.append("DEVIATION ALERT ACTIVE")
        else:
            parts.append(view.status_detail)
            parts.append(f"cross-track -- / limit {_fmt(view.threshold_m)} m")
            parts.append(f"fix {view.fix_label}")
            if view.satellites is not None:
                parts.append(f"satellites {view.satellites}")
            if view.last_known is not None:
                known_age = (view.timestamp_utc - view.last_known.timestamp_utc).total_seconds()
                parts.append(
                    f"last known {view.last_known.lat:.6f},{view.last_known.lon:.6f} "
                    f"({max(0.0, known_age):.1f} s ago, NOT current)"
                )
        return " | ".join(parts)

    def tick(self) -> MonitorView:
        now = self._clock()
        wall = self._wall_clock()
        self._evaluate(now, wall)
        view = self._view(now, wall)

        signature = (self._status.value, self._alert_active)
        due = (
            self._last_status_log_mono is None
            or signature != self._last_status_signature
            or now - self._last_status_log_mono >= self.config.status.interval_s
        )
        if due:
            self._last_status_signature = signature
            self._last_status_log_mono = now
            self._log.info("%s", self._status_line(view))

        if (
            self._last_render_mono is None
            or now - self._last_render_mono >= self.config.map.refresh_s
            or not self._rendered_once
        ):
            try:
                rendered_path = self._renderer.render(view)
                self._last_render_mono = now
                if not self._rendered_once and self.config.map.auto_open:
                    self._open_map(rendered_path)
                self._rendered_once = True
                self._render_error_logged = False
            except Exception:
                if not self._render_error_logged:
                    self._log.exception("Map rendering failed; monitoring continues")
                    self._render_error_logged = True

        if self._status != MonitorStatus.NO_DATA:
            row_signature = (self._status.value, self._alert_active)
            write_row = (
                self._new_position
                or row_signature != self._last_row_signature
                or (
                    self._status != MonitorStatus.OK
                    and (self._last_row_mono is None or now - self._last_row_mono >= 1.0)
                )
            )
            if write_row:
                self._storage.log(view)
                self._last_row_signature = row_signature
                self._last_row_mono = now
        self._new_position = False

        return view

    def _open_map(self, path: Path) -> None:
        try:
            webbrowser.open(path.resolve().as_uri())
        except Exception:
            self._log.debug("Could not open the map in a browser", exc_info=True)

    def run_source(self, source: Any) -> None:
        self._log.info("Course monitor is READ-ONLY: no commands are sent to the UAV")
        self._log.info(
            "Course %r with %d waypoints; cross-track threshold %.1f m; stale after %.1f s; min fix %s",
            self.course.name,
            len(self.course.waypoints),
            self.config.thresholds.cross_track_m,
            self.config.telemetry.stale_after_s,
            fix_label(self.config.telemetry.min_fix_type),
        )
        self._log.info("Map output: %s", self.config.map.output)
        self.tick()
        try:
            while True:
                try:
                    message = source.recv(timeout=0.5)
                except Exception:
                    self._log.exception("Telemetry receive failed; retrying in 1 s")
                    time.sleep(1.0)
                    continue
                if message is not None:
                    self.ingest(message)
                self.tick()
                if message is None and getattr(source, "exhausted", False):
                    self._log.info("Replay finished: %s messages", getattr(source, "messages_read", "?"))
                    break
        except KeyboardInterrupt:
            self._log.info("Stopped by operator")
        finally:
            self._storage.close()
            if self._feed is not None:
                self._feed.close()
            if self._alerts is not None:
                self._alerts.close()
            close = getattr(source, "close", None)
            if close is not None:
                close()

    def run(self) -> None:
        from .sources import MavlinkSource

        source = MavlinkSource(self.config.telemetry.connection)
        self.run_source(source)